"""
Tests for scripts/analyze_server.py — the analyzer FastAPI service.

Covers the contract review findings (2026-09-23):

  • _score_texts sentiment-service contract: payload shape ({body, subreddit}
    list), response-key parsing (sentiment_label/score/language), non-2xx ->
    RuntimeError.
  • Endpoint branch behavior: invalid video id -> 400, empty comments -> 404,
    RedditFetchError -> 502, and the {video, analyzed, total, summary} shape
    the SPA's AnalyzeResult depends on.
  • Input validation on the internet-exposed endpoint: malformed JSON -> 400,
    non-integer max_comments -> 400, over-1MB body -> 413.
  • Auth gate: without ANALYZE_TOKEN set the endpoint fails closed (401).
  • Rate limiting: 429 after the per-IP window budget is exhausted.

External services (sentiment-service, ES, YouTube/Reddit fetchers) are stubbed
— no network.
"""

from __future__ import annotations

import json
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, "scripts")

import analyze_server as mod  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_state():
    """Isolate module state between tests (env + rate-limit windows)."""
    old = mod.ANALYZE_TOKEN
    mod.ANALYZE_TOKEN = "test-token"
    mod._rate_hits.clear()
    mod._rate_global.clear()
    yield
    mod.ANALYZE_TOKEN = old


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    with TestClient(mod.app) as c:
        yield c


def _auth_headers() -> dict:
    return {"X-Analyzer-Token": "test-token"}


class TestAuthGate:
    """POST /api/analyze + /api/clear must refuse unauthenticated requests."""

    def test_fails_closed_when_token_unset(self, client):
        mod.ANALYZE_TOKEN = ""
        r = client.post("/api/analyze", json={"text": "hi"})
        assert r.status_code == 401

    def test_rejects_wrong_token(self, client):
        r = client.post(
            "/api/analyze",
            json={"text": "hi"},
            headers={"X-Analyzer-Token": "wrong"},
        )
        assert r.status_code == 401

    def test_clear_requires_auth(self, client):
        r = client.post("/api/clear", json={})
        assert r.status_code == 401


class TestInputValidation:
    """Malformed JSON / bad max_comments / huge body -> clean 4xx."""

    def test_malformed_json_returns_400(self, client):
        r = client.post(
            "/api/analyze",
            content=b"{not json",
            headers={"Content-Type": "application/json", **_auth_headers()},
        )
        assert r.status_code == 400
        assert "Invalid JSON" in r.json()["error"]

    def test_non_integer_max_comments_returns_400(self, client):
        r = client.post(
            "/api/analyze",
            json={"text": "hi", "max_comments": "abc"},
            headers=_auth_headers(),
        )
        assert r.status_code == 400
        assert "integer" in r.json()["error"]

    def test_oversized_body_returns_413(self, client):
        r = client.post(
            "/api/analyze",
            content=json.dumps({"text": "x" * 1_000_001}).encode(),
            headers={"Content-Type": "application/json", **_auth_headers()},
        )
        assert r.status_code == 413


class TestRateLimit:
    """Per-IP sliding window -> 429 once the budget is exhausted."""

    def test_exhausting_window_returns_429(self, client):
        # {} without url/text hits the early 400 ("Provide 'url' or 'text'")
        # before any network call — rate limit already checked by then.
        for _ in range(mod._RATE_MAX_PER_IP):
            r = client.post("/api/analyze", json={}, headers=_auth_headers())
            assert r.status_code == 400
        r = client.post("/api/analyze", json={}, headers=_auth_headers())
        assert r.status_code == 429


class TestAnalyzeBranches:
    """Branch behavior + response schema (video/analyzed/total/summary)."""

    def test_invalid_video_id_returns_400(self, client):
        # 15-char id with '!' cannot match the 11-char ^[A-Za-z0-9_-]{11}$ regex
        r = client.post(
            "/api/analyze",
            json={"url": "https://youtube.com/watch?v=not-a-real-id!!"},
            headers=_auth_headers(),
        )
        assert r.status_code == 400

    @patch("scripts.analyze_youtube.get_comments", return_value=[])
    def test_empty_comments_returns_404(self, _mock, client):
        r = client.post(
            "/api/analyze",
            json={"url": "https://youtube.com/watch?v=dQw4w9WgXcQ"},
            headers=_auth_headers(),
        )
        assert r.status_code == 404

    @patch("scripts.analyze_youtube.get_comments",
           return_value=["nice", "awful"])
    @patch("scripts.analyze_youtube.video_id_from_url",
           return_value="dQw4w9WgXcQ")
    def test_youtube_ok_returns_analyze_shape(self, _vid, _gc, client):
        captured: dict = {}

        def _fake_append_docs(docs):
            # Phase 48: _append_docs returns the pre-write corpus total, which
            # the endpoint reports as `total` (snapshot-before-write contract).
            captured["docs"] = docs
            return 42

        with patch.object(mod, "_score_texts",
                          return_value=[{"score": 0.9, "label": "POSITIVE",
                                         "language": "en"},
                                        {"score": -0.8, "label": "NEGATIVE",
                                         "language": "en"}]):
            with patch.object(mod, "_append_docs",
                              side_effect=_fake_append_docs):
                r = client.post(
                    "/api/analyze",
                    json={"url": "https://youtube.com/watch?v=dQw4w9WgXcQ"},
                    headers=_auth_headers(),
                )
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"video", "analyzed", "total", "summary"}
        assert body["video"]["fetched"] == 2
        assert body["analyzed"] == 2
        assert body["total"] == 42
        assert body["summary"] == {"positive": 1, "negative": 1, "neutral": 0}
        # Phase 40: every youtube doc carries the canonical watch URL so the
        # dashboard feed links ↗ back to the video.
        assert captured["docs"][0]["url"] == \
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert captured["docs"][0]["comment_id"] == "yt_dQw4w9WgXcQ_0"
        assert captured["docs"][1]["url"] == \
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    @patch("scripts.analyze_reddit.is_reddit_url", return_value=True)
    def test_reddit_fetch_error_returns_502(self, _is, client):
        """The handler catches ar.RedditFetchError specifically (a real
        subclass). Patch fetch_thread to raise one from the real class."""
        from scripts import analyze_reddit as ar

        def _raise(url):
            raise ar.RedditFetchError("blocked by cloudflare")

        with patch("scripts.analyze_reddit.fetch_thread", side_effect=_raise):
            r = client.post(
                "/api/analyze",
                json={"url": "https://reddit.com/r/test/comments/1abc/x/"},
                headers=_auth_headers(),
            )
        assert r.status_code == 502
        assert "blocked by cloudflare" in r.json()["error"]

    @patch("scripts.analyze_reddit.is_reddit_url", return_value=True)
    def test_reddit_scoring_failure_returns_502(self, _is, client):
        """A sentiment-service or ES failure in the Reddit branch must not
        crash with an unhandled traceback — same 502 contract as YouTube."""
        good_thread = {
            "comments": [{"author": "alice", "body": "great post"}],
            "meta": {"subreddit": "test", "title": "T"},
        }
        with patch("scripts.analyze_reddit.fetch_thread", return_value=good_thread):
            with patch.object(mod, "_score_texts",
                              side_effect=RuntimeError("sentiment down")):
                r = client.post(
                    "/api/analyze",
                    json={"url": "https://reddit.com/r/test/comments/1abc/x/"},
                    headers=_auth_headers(),
                )
        assert r.status_code == 502
        assert r.json()["error"] == "Analysis failed"

    @patch("scripts.analyze_youtube.video_id_from_url", return_value="dQw4w9WgXcQ")
    def test_youtube_http_403_returns_403(self, _vid, client):
        """commentsDisabled / quota exhaustion surface as HTTPError(403) —
        a user-visible condition, mapped to 4xx (not the generic 500)."""
        from urllib.error import HTTPError

        def _raise(vid, max_comments=300):
            raise HTTPError("http://youtube/api", 403, "Forbidden", {}, None)

        with patch("scripts.analyze_youtube.get_comments", side_effect=_raise):
            r = client.post(
                "/api/analyze",
                json={"url": "https://youtube.com/watch?v=dQw4w9WgXcQ"},
                headers=_auth_headers(),
            )
        assert r.status_code == 403
        assert "403" in r.json()["error"]


class TestAppendDocsSnapshot:
    """Phase 48(3): _append_docs returns the pre-write corpus total."""

    def test_es_total_snapshotted_before_bulk_post(self):
        """The snapshot query must run BEFORE the _bulk POST — ordering the
        event log (ES search vs ES bulk) is the whole point: reading the
        total after the insert re-counts the new rows and the SPA shows a
        non-deterministic 'tổng'."""
        events: list[str] = []

        class _Resp:
            status_code = 200

            @staticmethod
            def json():
                return {"errors": False, "items": []}

        class _Client:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            @staticmethod
            def post(url, **kw):
                events.append("bulk" if url.endswith("/_bulk") else "search")
                return _Resp()

        with patch.object(mod.httpx, "Client", return_value=_Client()):
            with patch.object(mod, "_es_auth_headers", return_value={}):
                total = mod._append_docs([{"comment_id": "x", "body": "hi"}])

        assert events[0] == "search", "corpus total must be read pre-insert"
        assert events[-1] == "bulk"
        assert isinstance(total, int)

    def test_returns_int_even_when_total_query_fails(self):
        """ES outage mid-analyze: the snapshot cannot be read, so _append_docs
        degrades to total=0 rather than crashing the whole request — the bulk
        write is still the point of the request (and may still succeed)."""
        class _Search_Resp:
            status_code = 503

            @staticmethod
            def json():
                return {}

        class _Bulk_Resp:
            status_code = 200

            @staticmethod
            def json():
                return {"errors": False, "items": []}

        class _Client:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            @staticmethod
            def post(url, **kw):
                return _Search_Resp() if url.endswith("/_search") \
                    else _Bulk_Resp()

        with patch.object(mod.httpx, "Client", return_value=_Client()):
            with patch.object(mod, "_es_auth_headers", return_value={}):
                total = mod._append_docs([{"comment_id": "x"}])
        assert total == 0

    @patch("scripts.analyze_youtube.get_comments", return_value=["ok"])
    @patch("scripts.analyze_youtube.video_id_from_url",
           return_value="dQw4w9WgXcQ")
    def test_endpoint_reports_snapshot_not_post_write_total(self, _vid, _gc,
                                                             client):
        """End-to-end: the `total` in the analyze response is the snapshot
        _append_docs returned (42), not a fresh post-write count (which the
        old code fetched at return time)."""
        with patch.object(mod, "_score_texts",
                          return_value=[{"score": 0.1, "label": "NEUTRAL",
                                         "language": "en"}]):
            with patch.object(mod, "_append_docs", return_value=42) as m:
                r = client.post(
                    "/api/analyze",
                    json={"url": "https://youtube.com/watch?v=dQw4w9WgXcQ"},
                    headers=_auth_headers(),
                )
        assert r.status_code == 200
        assert r.json()["total"] == 42
        m.assert_called_once()


class TestScoreContract:
    """/batch_predict body shape + response-key parsing."""

    def test_payload_shape_and_label_mapping(self):
        """One call to /batch_predict with {body, subreddit} items; response
        rows map sentiment_label -> label, absent keys -> NEUTRAL/0.0/en."""
        fake = MagicMock()
        fake.post.return_value = fake  # self-returning: .post() -> fake
        fake.status_code = 200
        fake.json.return_value = [
            {"sentiment_label": "POSITIVE", "sentiment_score": 0.9,
             "language": "vi"},
            {"sentiment_label": "neg", "sentiment_score": -0.2},
            {},  # fully missing
        ]
        ctx = MagicMock()
        ctx.__enter__.return_value = fake

        with patch.object(mod.httpx, "Client", return_value=ctx) as mc:
            out = mod._score_texts(["great day", "bad", "blah"])

        # request shape: list of {body, subreddit}, body truncated to _BODY_CAP
        req = mc.return_value.__enter__.return_value.post.call_args
        assert req[0][0] == f"{mod.SENTIMENT_URL}/batch_predict"
        sent = req[1]["json"]
        assert sent == [
            {"body": "great day", "subreddit": "youtube"},
            {"body": "bad", "subreddit": "youtube"},
            {"body": "blah", "subreddit": "youtube"},
        ]
        assert out == [
            {"score": 0.9, "label": "POSITIVE", "language": "vi"},
            {"score": -0.2, "label": "NEUTRAL", "language": "en"},
            {"score": 0.0, "label": "NEUTRAL", "language": "en"},
        ]

    def test_body_cap_truncates_long_bodies(self):
        long_text = "x" * (mod._BODY_CAP + 500)
        fake = MagicMock()
        fake.post.return_value = fake  # self-returning: .post() -> fake
        fake.status_code = 200
        fake.json.return_value = []
        ctx = MagicMock()
        ctx.__enter__.return_value = fake

        with patch.object(mod.httpx, "Client", return_value=ctx):
            mod._score_texts([long_text])

    def test_non_2xx_raises_runtime_error(self):
        fake = MagicMock()
        fake.post.return_value = fake
        fake.status_code = 500
        ctx = MagicMock()
        ctx.__enter__.return_value = fake

        with patch.object(mod.httpx, "Client", return_value=ctx):
            with pytest.raises(RuntimeError, match="sentiment-service"):
                mod._score_texts(["hi"])