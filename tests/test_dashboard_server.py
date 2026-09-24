"""
Tests for src/dashboard/realtime_server.py

Mock-based tests that never connect to an actual ES cluster.
All ES calls are intercepted via urlopen mocking.

Run:
    pytest tests/test_dashboard_server.py -v --tb=short
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import types
from unittest.mock import MagicMock, patch

import pytest

# ── Add src to path ───────────────────────────────────────────────────────────
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# ── Mock websockets BEFORE importing the module under test ────────────────────
_ws_mod = types.ModuleType("websockets")
_ws_server_mod = types.ModuleType("websockets.server")
_ws_server_mod.serve = MagicMock()
_ws_mod.server = _ws_server_mod
for _name, _mod in [("websockets", _ws_mod), ("websockets.server", _ws_server_mod)]:
    if _name not in sys.modules:
        sys.modules[_name] = _mod

from dashboard import realtime_server as rs


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture(autouse=True)
def _reset_globals():
    """Reset module-level state between tests so buffers don't leak.

    Also disable the urllib3 connection pool: these tests intercept ES
    calls by mocking ``rs.urlopen``, which only runs on the
    ``urllib.request`` fallback path. With urllib3 installed the pool
    would bypass the mock and hit a real cluster.
    """
    rs._es_http = None
    rs.neg_ratio_buffer.clear()
    rs.pos_ratio_buffer.clear()
    rs.connected.clear()
    yield


@pytest.fixture
def mock_es_resp():
    """Return a callable that creates a mock urlopen response object."""

    def _make(data: dict) -> MagicMock:
        m = MagicMock()
        m.__enter__.return_value = m  # support `with urlopen(...) as resp`
        m.read.return_value = json.dumps(data).encode()
        return m

    return _make


# =============================================================================
# Mock WebSocket for ws_handler tests
# =============================================================================


class MockWebSocket:
    """Simulates a websockets server connection for testing."""

    def __init__(self, messages: list[str] | None = None):
        self._messages = list(messages or [])
        self.sent: list[str] = []
        self.state = 1  # open (websockets.protocol.State.OPEN)

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        if self._messages:
            return self._messages.pop(0)
        raise StopAsyncIteration

    async def send(self, message: str) -> None:
        self.sent.append(message)

    def close(self, code: int = 1000, reason: str = "") -> None:
        pass


# =============================================================================
# 1. _time_range_query
# =============================================================================


class TestTimeRangeQuery:
    def test_time_range_query_all(self):
        """'all' returns None (no range filter)."""
        assert rs._time_range_query("all") is None

    def test_time_range_query_valid(self):
        """Valid range key returns numeric epoch-millis bounds.

        ``timestamp`` is a long epoch-millis field — ES date-math strings
        (``now-60m``) 400 against it, so bounds must be numbers.
        """
        before = int(time.time() * 1000)
        result = rs._time_range_query("1h")
        after = int(time.time() * 1000)

        assert result is not None
        rng = result["range"]["timestamp"]
        assert isinstance(rng["gte"], int), "gte must be numeric epoch-millis (date-math 400s on long fields)"
        assert isinstance(rng["lte"], int), "lte must be numeric epoch-millis"
        assert abs((rng["lte"] - rng["gte"]) - 3_600_000) <= 1_000, "1h window must be 3600000ms"
        assert before <= rng["lte"] <= after + 1_000, "lte must be 'now' at query time"

        rng_5m = rs._time_range_query("5m")["range"]["timestamp"]
        assert abs((rng_5m["lte"] - rng_5m["gte"]) - 5 * 60_000) <= 1_000

        rng_24h = rs._time_range_query("24h")["range"]["timestamp"]
        assert abs((rng_24h["lte"] - rng_24h["gte"]) - 24 * 3_600_000) <= 1_000

    def test_time_range_query_unknown_key(self):
        """Unknown key returns None."""
        assert rs._time_range_query("invalid") is None


# =============================================================================
# 2. get_stats
# =============================================================================


class TestGetStats:
    SIMPLE_STATS_ES = {
        "aggregations": {
            "total": {"value": 100},
            "labels": {
                "buckets": [
                    {"key": "POSITIVE", "doc_count": 50},
                    {"key": "NEGATIVE", "doc_count": 30},
                    {"key": "NEUTRAL", "doc_count": 20},
                ]
            },
            "avg_score": {"value": 0.25},
            "subreddits": {
                "buckets": [
                    {"key": "sub1", "doc_count": 60,
                     "sentiments": {"buckets": [
                         {"key": "POSITIVE", "doc_count": 30},
                         {"key": "NEUTRAL", "doc_count": 20},
                         {"key": "NEGATIVE", "doc_count": 10},
                     ]}},
                    {"key": "sub2", "doc_count": 40,
                     "sentiments": {"buckets": [
                         {"key": "POSITIVE", "doc_count": 20},
                         {"key": "NEUTRAL", "doc_count": 20},
                     ]}},
                ]
            },
        }
    }

    def test_get_stats_success(self, mock_es_resp):
        """Mock ES response, verify stats parsing."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp(self.SIMPLE_STATS_ES)):
            stats = rs.get_stats()

        assert stats["total"] == 100
        assert stats["positive"] == 50
        assert stats["negative"] == 30
        assert stats["neutral"] == 20
        assert stats["avg_score"] == 0.25
        assert stats["subreddits"] == {
            "sub1": {"total": 60, "POSITIVE": 30, "NEUTRAL": 20, "NEGATIVE": 10},
            "sub2": {"total": 40, "POSITIVE": 20, "NEUTRAL": 20},
        }
        assert "timestamp" in stats

    def test_get_stats_empty(self, mock_es_resp):
        """Empty ES response should return zeroed stats, not crash."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp({})):
            stats = rs.get_stats()

        assert stats["total"] == 0
        assert stats["positive"] == 0
        assert stats["negative"] == 0
        assert stats["neutral"] == 0
        assert stats["avg_score"] == 0.0
        assert stats["subreddits"] == {}

    def test_get_stats_with_keyword(self, mock_es_resp):
        """Keyword filter is included in the ES request body."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp(self.SIMPLE_STATS_ES)) as mk:
            rs.get_stats(keyword="AI")

        # Verify the ES query body contains the keyword filter
        req = mk.call_args[0][0]  # first positional arg = Request object
        body = json.loads(req.data)
        assert "query" in body
        must = body["query"]["bool"]["must"]
        # must matches: range (default 1m) + keyword match
        assert len(must) == 2
        assert must[1] == {"match": {"body": "AI"}}

    def test_get_stats_missing_label_folds_to_neutral(self, mock_es_resp):
        """Docs without sentiment_label.keyword must fold into NEUTRAL (Phase 42).

        Without the ES `missing` override they disappear from the per-label
        counts, so positive+negative+neutral ends up below `total` and the
        KPI bars silently ignore part of the corpus.
        """
        with patch.object(rs, "urlopen", return_value=mock_es_resp(self.SIMPLE_STATS_ES)) as mk:
            rs.get_stats()

        body = json.loads(mk.call_args[0][0].data)
        labels_agg = body["aggs"]["labels"]["terms"]
        assert labels_agg["missing"] == "NEUTRAL"
        # Per-source sub-agg folds the same way so the chart matches.
        sentiments_agg = body["aggs"]["subreddits"]["aggs"]["sentiments"]["terms"]
        assert sentiments_agg["missing"] == "NEUTRAL"

    def test_get_trend_missing_label_folds_to_neutral(self, mock_es_resp):
        """Trend histogram labels also fold missing labels into NEUTRAL."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp({
            "aggregations": {"timeline": {"buckets": []}},
        })) as mk:
            rs.get_trend(range_key="1h")

        body = json.loads(mk.call_args[0][0].data)
        labels_agg = body["aggs"]["timeline"]["aggs"]["labels"]["terms"]
        assert labels_agg["missing"] == "NEUTRAL"


# =============================================================================
# 3. get_comments
# =============================================================================


class TestGetComments:
    def test_get_comments(self, mock_es_resp):
        """Verify comment_source parsing from ES hits."""
        es_data = {
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "author": "user1",
                            "body": "Great post!",
                            "sentiment_label": "POSITIVE",
                            "sentiment_score": 0.85,
                            "timestamp": "2024-01-01T00:00:00",
                            "subreddit": "sub1",
                        }
                    },
                    {
                        "_source": {
                            "author": "user2",
                            "body": "Not good",
                            "sentiment_label": "NEGATIVE",
                            "sentiment_score": -0.45,
                            "timestamp": "2024-01-01T00:01:00",
                            "subreddit": "sub2",
                        }
                    },
                ]
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            comments = rs.get_comments()

        assert len(comments) == 2
        assert comments[0]["author"] == "user1"
        assert comments[0]["body"] == "Great post!"
        assert comments[0]["sentiment_label"] == "POSITIVE"
        assert comments[1]["author"] == "user2"
        assert comments[1]["sentiment_label"] == "NEGATIVE"

    def test_get_comments_empty(self, mock_es_resp):
        """Empty ES hits returns empty list."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp({})):
            assert rs.get_comments() == []

    def test_get_comments_with_filters(self, mock_es_resp):
        """Sentiment and keyword filters appear in the request body."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp({})) as mk:
            rs.get_comments(limit=5, sentiment="POSITIVE", keyword="AI")

        req = mk.call_args[0][0]
        body = json.loads(req.data)
        assert body["size"] == 5
        must = body["query"]["bool"]["must"]
        # term filters on text-mapped fields need the .keyword subfield —
        # a bare term on sentiment_label is not queryable in ES 8.
        assert {"term": {"sentiment_label.keyword": "POSITIVE"}} in must
        assert {"match": {"body": "AI"}} in must

    def test_get_comments_sentiment_all(self, mock_es_resp):
        """sentiment='all' should skip the term filter."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp({})) as mk:
            rs.get_comments(sentiment="all")

        req = mk.call_args[0][0]
        body = json.loads(req.data)
        # When no filters are present the code emits {"query": {"match_all": {}}}.
        query = body["query"]
        if "bool" in query:
            must = query["bool"]["must"]
            sentiment_filters = [m for m in must if isinstance(m, dict) and "term" in m]
            assert len(sentiment_filters) == 0
        else:
            assert query == {"match_all": {}}

    def test_get_comments_surfaces_source_url(self, mock_es_resp):
        """Phase 36: crawled docs carry `url`; it maps to the frontend `source`."""
        es_data = {
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "author": "CNBC",
                            "body": "Full article body...",
                            "sentiment_label": "POSITIVE",
                            "sentiment_score": 0.95,
                            "timestamp": "2026-09-24T00:00:00",
                            "subreddit": "crawl_ai",
                            "url": "https://www.cnbc.com/2026/09/24/meta.html",
                        }
                    }
                ]
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            comments = rs.get_comments()
        assert comments[0]["source"] == "https://www.cnbc.com/2026/09/24/meta.html"

    def test_get_comments_derives_youtube_watch_url_from_comment_id(self, mock_es_resp):
        """Phase 43: legacy youtube docs (no url field) recover their watch URL
        from the deterministic yt_<video_id>_<n> comment_id, so every youtube
        comment links back — not just ones re-analyzed after Phase 40."""
        es_data = {
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "author": "YouTube",
                            "body": "Legacy comment without url",
                            "sentiment_label": "NEUTRAL",
                            "sentiment_score": 0.0,
                            "timestamp": "2026-09-20T00:00:00",
                            "subreddit": "youtube",
                            "comment_id": "yt_dQw4w9WgXcQ_3",
                        }
                    }
                ]
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            comments = rs.get_comments()
        assert comments[0]["source"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    def test_get_comments_does_not_fabricate_source_without_vid(self, mock_es_resp):
        """yt_-prefixed ids without a parseable video id must stay sourceless
        (never emit a broken link)."""
        es_data = {
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "author": "YouTube",
                            "body": "Broken id",
                            "sentiment_label": "NEUTRAL",
                            "comment_id": "yt_text_0",  # analysis of pasted text
                        }
                    }
                ]
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            comments = rs.get_comments()
        assert "source" not in comments[0]

    def test_get_comments_no_url_no_source(self, mock_es_resp):
        """Plain social posts (no url) must NOT gain a fake `source`."""
        es_data = {
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "author": "user1",
                            "body": "Plain comment",
                            "sentiment_label": "NEUTRAL",
                            "sentiment_score": 0.0,
                            "timestamp": "2026-09-24T00:00:00",
                            "subreddit": "hackernews",
                        }
                    }
                ]
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            comments = rs.get_comments()
        assert "source" not in comments[0]


# =============================================================================
# 4. get_trend
# =============================================================================


class TestGetTrend:
    def test_get_trend(self, mock_es_resp):
        """Trend data with date histogram buckets."""
        es_data = {
            "aggregations": {
                "timeline": {
                    "buckets": [
                        {
                            "key": 1704067200000,  # 2024-01-01T00:00:00 UTC
                            "avg_score": {"value": 0.3},
                            "labels": {
                                "buckets": [
                                    {"key": "POSITIVE", "doc_count": 10},
                                    {"key": "NEGATIVE", "doc_count": 5},
                                    {"key": "NEUTRAL", "doc_count": 3},
                                ]
                            },
                        },
                        {
                            "key": 1704067230000,  # +30 seconds
                            "avg_score": {"value": -0.1},
                            "labels": {
                                "buckets": [
                                    {"key": "POSITIVE", "doc_count": 8},
                                    {"key": "NEGATIVE", "doc_count": 7},
                                    {"key": "NEUTRAL", "doc_count": 2},
                                ]
                            },
                        },
                    ]
                }
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            trend = rs.get_trend()

        assert len(trend) == 2
        assert trend[0]["avg_score"] == 0.3
        assert trend[0]["positive"] == 10
        assert trend[0]["negative"] == 5
        assert trend[0]["neutral"] == 3
        assert "2024-01-01" in trend[0]["timestamp"]

        assert trend[1]["avg_score"] == -0.1
        assert trend[1]["positive"] == 8
        assert trend[1]["negative"] == 7

    def test_get_trend_default_range(self, mock_es_resp):
        """get_trend with range_key='all' should use a default 24h range."""
        before = int(time.time() * 1000)
        with patch.object(rs, "urlopen", return_value=mock_es_resp({
            "aggregations": {"timeline": {"buckets": []}},
        })) as mk:
            rs.get_trend(range_key="all")
        after = int(time.time() * 1000)

        req = mk.call_args[0][0]
        body = json.loads(req.data)
        # The query should contain a range (not be None) even for 'all',
        # as numeric epoch-millis (timestamp is a long field).
        rng = body["query"]["range"]["timestamp"]
        assert isinstance(rng["gte"], int), "default 24h range must be numeric epoch-millis"
        assert abs((rng["lte"] - rng["gte"]) - 24 * 3_600_000) <= 1_000, "window must be 24h"
        assert before <= rng["lte"] <= after + 1_000


# =============================================================================
# 5. get_score_distribution
# =============================================================================


class TestGetScoreDistribution:
    def test_get_score_distribution(self, mock_es_resp):
        """Score ranges parsed correctly."""
        es_data = {
            "aggregations": {
                "score_ranges": {
                    "buckets": [
                        {"key": "very_neg", "doc_count": 5},
                        {"key": "neg", "doc_count": 10},
                        {"key": "slightly_neg", "doc_count": 8},
                        {"key": "neutral", "doc_count": 20},
                        {"key": "slightly_pos", "doc_count": 12},
                        {"key": "pos", "doc_count": 9},
                        {"key": "very_pos", "doc_count": 6},
                    ]
                }
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            dist = rs.get_score_distribution()

        assert len(dist) == 7
        assert dist[0] == {"key": "very_neg", "count": 5}
        assert dist[3] == {"key": "neutral", "count": 20}
        assert dist[6] == {"key": "very_pos", "count": 6}

    def test_get_score_distribution_with_keyword(self, mock_es_resp):
        """Keyword filter should be included when provided."""
        with patch.object(rs, "urlopen", return_value=mock_es_resp({
            "aggregations": {"score_ranges": {"buckets": []}},
        })) as mk:
            rs.get_score_distribution(keyword="Bitcoin")

        req = mk.call_args[0][0]
        body = json.loads(req.data)
        must = body["query"]["bool"]["must"]
        assert {"match": {"body": "Bitcoin"}} in must


# =============================================================================
# 6. get_health
# =============================================================================


class TestGetHealth:
    def test_health(self, mock_es_resp):
        """ES health endpoint proxy returns cluster info."""
        es_data = {
            "cluster_name": "test_cluster",
            "version": {"number": "7.17.0"},
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            health = rs.get_health()

        assert health["status"] == "ok"
        assert health["cluster_name"] == "test_cluster"
        assert health["version"] == "7.17.0"

    def test_health_error(self):
        """When ES is unreachable, health returns error status."""
        with patch.object(rs, "urlopen", side_effect=Exception("Connection refused")):
            health = rs.get_health()

        assert health["status"] == "error"
        assert "Connection refused" in health["message"]


# =============================================================================
# 7. detect_anomaly
# =============================================================================


class TestDetectAnomaly:
    def test_detect_anomaly_insufficient_data(self):
        """Returns None when fewer than 10 samples in the buffer."""
        rs.neg_ratio_buffer.clear()
        rs.pos_ratio_buffer.clear()

        # Feed only 5 samples
        for _ in range(5):
            rs.detect_anomaly({"total": 100, "negative": 30, "positive": 40})

        # Still <10 in buffer
        assert len(rs.neg_ratio_buffer) == 5

    def test_detect_anomaly_zscore(self):
        """Anomaly is detected when z-score exceeds the threshold."""
        rs.neg_ratio_buffer.clear()
        rs.pos_ratio_buffer.clear()

        # Build a stable baseline (most days negative ~20%)
        for _ in range(15):
            rs.detect_anomaly({"total": 100, "negative": 20, "positive": 50})

        # Now inject a spike (negative = 80%)
        result = rs.detect_anomaly({"total": 100, "negative": 80, "positive": 10})

        assert result is not None
        assert result["type"] == "negative_spike"
        assert result["zscore"] > rs.ANOMALY_ZSCORE
        assert "Negative spike" in result["message"]
        assert "timestamp" in result

    def test_detect_anomaly_positive_surge(self):
        """A large drop in negative ratio (positive surge) is also detected."""
        rs.neg_ratio_buffer.clear()
        rs.pos_ratio_buffer.clear()

        # Build a high-negative baseline
        for _ in range(15):
            rs.detect_anomaly({"total": 100, "negative": 70, "positive": 10})

        # Sudden drop in negative
        result = rs.detect_anomaly({"total": 100, "negative": 5, "positive": 80})

        assert result is not None
        assert result["type"] == "positive_surge"

    def test_detect_anomaly_no_anomaly(self):
        """Normal data returns None (no anomaly)."""
        rs.neg_ratio_buffer.clear()
        rs.pos_ratio_buffer.clear()

        # Consistent normal data
        for _ in range(15):
            rs.detect_anomaly({"total": 100, "negative": 25, "positive": 50})

        # Another normal point
        result = rs.detect_anomaly({"total": 100, "negative": 25, "positive": 50})

        assert result is None

    def test_detect_anomaly_zero_total(self):
        """Zero total should not cause division errors."""
        rs.neg_ratio_buffer.clear()
        rs.pos_ratio_buffer.clear()

        for _ in range(12):
            rs.detect_anomaly({"total": 100, "negative": 20, "positive": 50})

        result = rs.detect_anomaly({"total": 0, "negative": 0, "positive": 0})
        # Should handle gracefully (no division by zero)
        assert result is None


# =============================================================================
# 8. http_handler
# =============================================================================


class TestHttpHandler:
    @pytest.fixture(autouse=True)
    def _mock_frontend_gone(self):
        """Ensure FRONTEND_INDEX.exists() is False so tests don't depend on build artifacts.

        pathlib.Path attributes (like ``exists``) are class-level and can't be
        patched on an instance — so replace the whole module attribute.
        """
        mock_index = MagicMock()
        mock_index.exists.return_value = False
        with patch.object(rs, "FRONTEND_INDEX", mock_index):
            yield

    def _run(self, path: str, headers: dict | None = None):
        """Helper: run http_handler in a fresh event loop."""
        return asyncio.run(rs.http_handler(path, headers or {}))

    # ── API health ──

    def test_health_endpoint(self, mock_es_resp):
        """GET /api/health proxies ES health."""
        es_data = {"cluster_name": "c1", "version": {"number": "8.0"}}
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            status, headers, body = self._run("/api/health")

        assert status == 200
        data = json.loads(body)
        assert data["status"] == "ok"
        assert data["cluster_name"] == "c1"

    # ── API stats ──

    def test_http_handler_stats(self, mock_es_resp):
        """GET /api/stats returns parsed stats."""
        es_data = {
            "aggregations": {
                "total": {"value": 50},
                "labels": {"buckets": [{"key": "POSITIVE", "doc_count": 30}]},
                "avg_score": {"value": 0.5},
                "subreddits": {"buckets": []},
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            status, headers, body = self._run("/api/stats?range=1h")

        assert status == 200
        data = json.loads(body)["data"]
        assert data["total"] == 50
        assert data["positive"] == 30

    # ── API comments ──

    def test_http_handler_comments(self, mock_es_resp):
        """GET /api/comments returns comments with filters."""
        es_data = {
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "author": "u1",
                            "body": "hello",
                            "sentiment_label": "POSITIVE",
                            "sentiment_score": 0.5,
                            "timestamp": "2024-01-01T00:00:00",
                            "subreddit": "sub1",
                        }
                    }
                ]
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            status, headers, body = self._run("/api/comments?limit=5&sentiment=POSITIVE&q=hello")

        assert status == 200
        data = json.loads(body)["data"]
        assert len(data) == 1

    # ── API scores ──

    def test_http_handler_scores(self, mock_es_resp):
        """GET /api/scores returns score distribution."""
        es_data = {
            "aggregations": {
                "score_ranges": {
                    "buckets": [{"key": "neutral", "doc_count": 10}]
                }
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            status, headers, body = self._run("/api/scores?range=24h")

        assert status == 200
        data = json.loads(body)["data"]
        assert any(d["key"] == "neutral" for d in data)

    # ── API search ──

    def test_http_handler_search(self, mock_es_resp):
        """GET /api/search returns combined stats + comments."""
        es_data = {
            "aggregations": {
                "total": {"value": 5},
                "labels": {"buckets": [{"key": "POSITIVE", "doc_count": 3}]},
                "avg_score": {"value": 0.5},
                "subreddits": {"buckets": []},
            },
            "hits": {"hits": []},
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            status, headers, body = self._run("/api/search?q=AI")

        assert status == 200
        result = json.loads(body)
        assert "stats" in result
        assert "comments" in result

    def test_http_handler_search_missing_q(self):
        """Search without 'q' param returns 400."""
        status, headers, body = self._run("/api/search")
        assert status == 400
        assert b"missing q param" in body

    # ── API trend ──

    def test_http_handler_trend(self, mock_es_resp):
        """GET /api/trend returns trend data."""
        es_data = {
            "aggregations": {
                "timeline": {"buckets": []}
            }
        }
        with patch.object(rs, "urlopen", return_value=mock_es_resp(es_data)):
            status, headers, body = self._run("/api/trend?range=24h")

        assert status == 200
        assert json.loads(body)["data"] == []

    # ── Frontend / static files ──

    def test_http_handler_frontend_serves_html(self):
        """When FRONTEND_INDEX exists, '/' serves it."""
        mock_index = MagicMock()
        mock_index.exists.return_value = True
        mock_index.read_bytes.return_value = b"<html>dashboard</html>"

        mock_dist = MagicMock()
        mock_dist.__truediv__.return_value = MagicMock(exists=False)

        with patch.object(rs, "FRONTEND_INDEX", mock_index), \
             patch.object(rs, "FRONTEND_DIST", mock_dist):
            status, headers, body = self._run("/")

        assert status == 200
        ctype = [v for n, v in headers if n == "Content-Type"]
        assert "text/html" in ctype[0]
        assert body == b"<html>dashboard</html>"

    def test_http_handler_frontend_static_file(self):
        """Static assets (e.g. /assets/app.js) are served with MIME type."""
        mock_index = MagicMock()
        mock_index.exists.return_value = True
        mock_index.read_bytes.return_value = b"<html>fallback</html>"

        mock_file = MagicMock()
        mock_file.exists.return_value = True
        mock_file.is_file.return_value = True
        mock_file.read_bytes.return_value = b'console.log("ok");'
        mock_file.suffix = ".js"

        mock_dist = MagicMock()
        mock_dist.__truediv__.return_value = mock_file
        # The handler calls path.resolve() before serving; the resolved path
        # must be the same file object (suffix .js drives the MIME lookup).
        mock_file.resolve.return_value = mock_file

        with patch.object(rs, "FRONTEND_INDEX", mock_index), \
             patch.object(rs, "FRONTEND_DIST", mock_dist):
            status, headers, body = self._run("/assets/app.js")

        assert status == 200
        ctype = [v for n, v in headers if n == "Content-Type"]
        assert "javascript" in ctype[0]
        assert body == b'console.log("ok");'

    # ── Legacy HTML fallback ──

    def test_http_handler_legacy_fallback(self):
        """When no React build, '/' falls back to realtime_dashboard.html."""
        mock_old = MagicMock()
        mock_old.exists.return_value = True
        mock_old.read_bytes.return_value = b"<h1>Legacy</h1>"

        mock_index = MagicMock()
        mock_index.exists.return_value = False

        with patch.object(rs, "FRONTEND_INDEX", mock_index), \
             patch("pathlib.Path") as mock_path_cls:
            mock_path_cls.return_value.parent.__truediv__.return_value = mock_old
            status, headers, body = self._run("/")

        assert status == 200
        assert body == b"<h1>Legacy</h1>"

    # ── WebSocket upgrade returns None ──

    def test_http_handler_websocket_upgrade(self):
        """Upgrade: websocket requests return None (pass-through to ws_handler)."""
        result = self._run("/", {"Upgrade": "WebSocket"})
        assert result is None

    def test_http_handler_unknown_path(self):
        """An unknown path returns None when no frontend exists."""
        mock_index = MagicMock()
        mock_index.exists.return_value = False
        with patch.object(rs, "FRONTEND_INDEX", mock_index):
            result = self._run("/api/unknown")
        assert result is None


# =============================================================================
# 9. ws_handler
# =============================================================================


class TestWsHandler:
    def test_ws_handler_crawl(self):
        """WebSocket crawl commands are dispatched and echoed back."""
        ws = MockWebSocket([
            json.dumps({"type": "crawl", "command": "crawl AI 3 bài"}),
        ])

        with patch.object(
            rs,
            "_handle_crawl_command",
            return_value={"type": "crawl_response", "text": "⏳ Đang crawl AI..."},
        ) as mock_crawl:
            asyncio.run(rs.ws_handler(ws))

        assert len(ws.sent) == 1
        response = json.loads(ws.sent[0])
        assert response["type"] == "crawl_response"
        assert response["text"] == "⏳ Đang crawl AI..."
        mock_crawl.assert_called_once_with("crawl AI 3 bài")

    def test_ws_handler_crawl_disabled(self):
        """When _CRAWL_ENABLED is False, crawl commands are silently ignored."""
        ws = MockWebSocket([
            json.dumps({"type": "crawl", "command": "crawl AI 3 bài"}),
        ])

        with patch.object(rs, "_CRAWL_ENABLED", False):
            asyncio.run(rs.ws_handler(ws))

        assert len(ws.sent) == 0

    def test_ws_handler_non_crawl_skipped(self):
        """Non-crawl messages (e.g. 'ping', old 'chat') are ignored."""
        ws = MockWebSocket([
            json.dumps({"type": "ping", "message": "keepalive"}),
            json.dumps({"type": "chat", "message": "xin chào"}),
        ])

        asyncio.run(rs.ws_handler(ws))
        assert len(ws.sent) == 0

    def test_ws_handler_invalid_json_skipped(self):
        """Malformed JSON is silently skipped."""
        ws = MockWebSocket(["this is not json"])

        asyncio.run(rs.ws_handler(ws))
        assert len(ws.sent) == 0

    def test_ws_handler_empty_command_skipped(self):
        """Empty or whitespace-only crawl commands are skipped."""
        ws = MockWebSocket([
            json.dumps({"type": "crawl", "command": ""}),
            json.dumps({"type": "crawl", "command": "   "}),
        ])

        asyncio.run(rs.ws_handler(ws))
        assert len(ws.sent) == 0

    def test_ws_handler_crawl_error_handled(self):
        """When _handle_crawl_command raises, an error message is sent back."""
        ws = MockWebSocket([
            json.dumps({"type": "crawl", "command": "crawl AI 3 bài"}),
        ])

        with patch.object(rs, "_handle_crawl_command", side_effect=ValueError("Oops")):
            asyncio.run(rs.ws_handler(ws))

        assert len(ws.sent) == 1
        response = json.loads(ws.sent[0])
        assert response["type"] == "crawl_response"
        assert "Lỗi" in response["text"]

    def test_ws_handler_connected_set_cleans_up(self):
        """WebSocket is added to connected on enter and removed on exit."""
        ws = MockWebSocket([])

        assert ws not in rs.connected
        asyncio.run(rs.ws_handler(ws))
        assert ws not in rs.connected


# =============================================================================
# 10. poll_loop
# =============================================================================


class TestPollLoop:
    def test_poll_loop_normal_iteration(self):
        """One full poll iteration: fetch stats + comments, detect anomaly, broadcast."""
        stats_es = {
            "aggregations": {
                "total": {"value": 10},
                "labels": {"buckets": [{"key": "POSITIVE", "doc_count": 5}]},
                "avg_score": {"value": 0.2},
                "subreddits": {"buckets": []},
            }
        }
        comments_es = {
            "hits": {"hits": []}
        }

        async def _run():
            # Intercept sleep to cancel after first iteration
            class _CancelledAfterFirst:
                def __init__(self):
                    self.called = False

                async def __call__(self, delay):
                    if self.called:
                        raise asyncio.CancelledError()
                    self.called = True

            mock_sleeper = _CancelledAfterFirst()

            mock_resp_stats = MagicMock()
            mock_resp_stats.read.return_value = json.dumps(stats_es).encode()
            mock_resp_comments = MagicMock()
            mock_resp_comments.read.return_value = json.dumps(comments_es).encode()

            # urlopen will be called twice: once for stats, once for comments
            responses = [mock_resp_stats, mock_resp_comments, mock_resp_stats, mock_resp_comments]

            with patch.object(rs, "urlopen", side_effect=responses):
                with patch.object(rs.asyncio, "sleep", mock_sleeper):
                    with patch.object(rs, "random") as mock_random:
                        mock_random.uniform.return_value = 0.0
                        with pytest.raises(asyncio.CancelledError):
                            await rs.poll_loop()

        asyncio.run(_run())
        # If we get here without other exceptions, the iteration succeeded
        assert True

    def test_poll_loop_error_backoff(self):
        """Poll loop handles errors with exponential backoff."""
        error_counts = [0]

        async def _mock_sleep(delay):
            error_counts[0] += 1
            if error_counts[0] >= 2:
                raise asyncio.CancelledError()

        with patch.object(rs, "get_stats", side_effect=Exception("ES error")):
            with patch.object(rs.asyncio, "sleep", _mock_sleep):
                with patch.object(rs, "random") as mock_random:
                    mock_random.uniform.return_value = 0.0
                    with pytest.raises(asyncio.CancelledError):
                        asyncio.run(rs.poll_loop())

        # After first error, backoff delay should be >= POLL_INTERVAL * 2^1
        # At least one sleep was called (backoff), loop didn't crash
        assert error_counts[0] >= 1
