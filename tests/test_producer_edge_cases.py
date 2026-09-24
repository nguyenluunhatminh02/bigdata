"""
Edge-case tests for the HN / NewsAPI / RSS producers' parsing logic.

Targets the parsing units the existing suite leaves at ~33-36% coverage:
`_json_get`, `_fetch_comments` (short/missing/deleted items, recursion
cutoff), `_matches_keyword` with a real keyword, `_article_id` stability,
`_fetch_rss` (CDATA, dc:creator, missing pubDate, description-only,
too-short bodies, malformed XML, fetch errors, bad UTF-8), and the three
`run()` poll loops (status != "ok", dedup, keyword filtering, feed error).

No real network: each producer binds `urlopen` directly via
`from urllib.request import urlopen`, so `patch.object(mod, "urlopen", ...)`
(or `mod._json_get`) is the right seam. Kafka is untouched through the
`import_producer_module` conftest fixture (patches `make_producer` + env).

Note: modules read env at import time; always re-import under the fixture
so env/patches apply.
"""

from __future__ import annotations

import json
import sys
import time
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import pytest

# -- Helpers -----------------------------------------------------------------

PRODUCER_MODULES = (
    "src.producers.hackernews_producer",
    "src.producers.newsapi_producer",
    "src.producers.rss_producer",
)


@pytest.fixture(autouse=True)
def _cleanup_producer_modules():
    """Drop re-imported producer modules from sys.modules after each test.

    `import_producer_module` imports modules under patched env vars; leaving
    them cached would taint later direct imports elsewhere in the suite
    (e.g. SEARCH_KEYWORD="ai" leaking into tests that expect "").
    """
    yield
    for name in PRODUCER_MODULES:
        sys.modules.pop(name, None)


class _FakeResp:
    def __init__(self, data: bytes):
        self._data = data

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(data: bytes, *, error: Exception | None = None):
    """urlopen replacement: returns canned bytes, or raises `error`."""

    def _fake(request, timeout=15):
        if error is not None:
            raise error
        return _FakeResp(data)

    return _fake


SAMPLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test</title><item>
  <title>Hello CDATA world</title>
  <link>https://example.com/1</link>
  <description><![CDATA[Some <b>rich</b> text]]></description>
  <pubDate>Mon, 01 Jul 2024 12:00:00 GMT</pubDate>
  <dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">alice</dc:creator>
</item><item>
  <title>No pubdate item</title>
  <link>https://example.com/2</link>
  <description>Plain desc</description>
</item><item>
  <description>Only description, no title, short</description>
  <link>https://example.com/3</link>
</item><item>
  <link>https://example.com/4</link>
  <pubDate>bad-date</pubDate>
</item></channel></rss>"""


def run_loop_once(mod, *, json_get=None, fetch_rss=None) -> MagicMock:
    """Runs `mod.run()` for exactly one poll and returns the mocked
    `send_to_kafka` (kept as a reference so its call history remains
    assertable after all patches unwrap).

    Patches: install_shutdown_hook / flush_all no-ops, shutdown_requested
    -> False then True (exit after one poll), send_to_kafka -> True.
    Optionally replaces `_json_get` / `_fetch_rss`.
    """
    with ExitStack() as stack:
        if json_get is not None:
            stack.enter_context(patch.object(mod, "_json_get", side_effect=json_get))
        if fetch_rss is not None:
            stack.enter_context(patch.object(mod, "_fetch_rss", side_effect=fetch_rss))
        stack.enter_context(patch.object(mod, "install_shutdown_hook"))
        stack.enter_context(patch.object(mod, "shutdown_requested", side_effect=[False, True]))
        stack.enter_context(patch.object(mod, "flush_all"))
        mock_send = stack.enter_context(patch.object(mod, "send_to_kafka", return_value=True))
        mod.run()
    return mock_send


# -- HackerNews --------------------------------------------------------------


class TestHackerNewsEdge:
    def test_json_get_parses_successfully(self, import_producer_module):
        mod = import_producer_module("hackernews_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(
            mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(b'{"ok": true}')
        ):
            assert mod._json_get("https://x")["ok"] is True

    def test_json_get_malformed_propagates_error(self, import_producer_module):
        """Malformed JSON is a hard failure — run() catches it at the poll level."""
        mod = import_producer_module("hackernews_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(
            mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(b"<<<not json")
        ):
            with pytest.raises(json.JSONDecodeError):
                mod._json_get("https://x")

    def test_fetch_comments_skips_non_comment_and_short_text(
        self, import_producer_module
    ):
        """Non-comment types and <5-char bodies are dropped; missing author falls back."""
        mod = import_producer_module("hackernews_producer", env={"POLL_INTERVAL": "1"})
        responses = {
            "1": {"type": "story", "text": "not a comment"},
            "2": {"type": "comment", "text": "hi"},  # too short
            "3": {"type": "comment", "text": "A real comment here", "time": 100},
        }

        def fake(url, timeout=15):
            key = url.rsplit("/", 1)[-1].removesuffix(".json")
            return responses[key]

        with patch.object(mod, "_json_get", side_effect=fake):
            results = mod._fetch_comments([1, 2, 3], max_depth=1)
        assert len(results) == 1
        assert results[0]["comment_id"] == "hn_3"
        assert results[0]["author"] == "anonymous"
        assert results[0]["created_utc"] == 100.0

    def test_fetch_comments_none_item(self, import_producer_module):
        """Deleted/missing item (None) is skipped without crash."""
        mod = import_producer_module("hackernews_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(mod, "_json_get", return_value=None):
            assert mod._fetch_comments([42], max_depth=1) == []

    def test_fetch_comments_recursion_cutoff(self, import_producer_module):
        """max_depth limits traversal: parent + child fetched, grandchild not."""
        mod = import_producer_module("hackernews_producer", env={"POLL_INTERVAL": "1"})
        parent = {"type": "comment", "text": "parent text", "by": "a", "time": 1, "kids": [2]}
        child = {"type": "comment", "text": "child text", "by": "b", "time": 2, "kids": [3]}
        grandchild = {"type": "comment", "text": "grandchild text", "by": "c", "time": 3}

        def fake(url, timeout=15):
            sid = int(url.rsplit("/", 1)[-1].removesuffix(".json"))
            return {1: parent, 2: child, 3: grandchild}[sid]

        with patch.object(mod, "_json_get", side_effect=fake):
            results = mod._fetch_comments([1], max_depth=2)
        ids = {r["comment_id"] for r in results}
        assert {"hn_1", "hn_2"} <= ids
        assert "hn_3" not in ids

    def test_fetch_comments_kids_capped_at_20(self, import_producer_module):
        """Only the first 20 kids are fetched."""
        mod = import_producer_module("hackernews_producer", env={"POLL_INTERVAL": "1"})
        calls = []

        def fake(url, timeout=15):
            calls.append(url)
            return None

        with patch.object(mod, "_json_get", side_effect=fake):
            mod._fetch_comments(list(range(1, 30)), max_depth=1)
        assert len(calls) == 20

    def test_matches_keyword_with_active_keyword(self, import_producer_module):
        """Keyword filter is case-insensitive over title and text."""
        mod = import_producer_module(
            "hackernews_producer", env={"SEARCH_KEYWORD": "OPENAI", "POLL_INTERVAL": "1"}
        )
        assert mod._matches_keyword({"title": "OpenAI releases new model"}) is True
        assert mod._matches_keyword({"title": "Sports", "text": "nothing"}) is False
        assert mod._matches_keyword({"title": "", "text": "talks about openai here"}) is True

    def test_run_story_and_comment_flow(self, import_producer_module):
        """Full poll: matching story + its comment sent; non-matching story skipped."""
        mod = import_producer_module(
            "hackernews_producer", env={"SEARCH_KEYWORD": "ai", "POLL_INTERVAL": "0"}
        )
        responses = {
            "https://hacker-news.firebaseio.com/v0/topstories.json": [1, 2],
            "https://hacker-news.firebaseio.com/v0/item/1.json": {"type": "story", "title": "AI breakthrough", "by": "a1", "time": 10, "kids": [11]},
            "https://hacker-news.firebaseio.com/v0/item/2.json": {"type": "story", "title": "Sports weekend", "by": "a2", "time": 20},
            "https://hacker-news.firebaseio.com/v0/item/11.json": {"type": "comment", "text": "This is about AI stuff", "by": "u1", "time": 5},
        }

        def fake(url, timeout=15):
            return responses[url]

        mock_send = run_loop_once(mod, json_get=fake)
        sent_ids = [c.args[2]["comment_id"] for c in mock_send.call_args_list]
        assert sent_ids == ["hn_story_1", "hn_11"]
        # Sports story was filtered by keyword — never sent.
        assert "hn_story_2" not in sent_ids

    def test_run_comments_filtered_by_keyword(self, import_producer_module):
        """Comments not containing the keyword are dropped in run()."""
        mod = import_producer_module(
            "hackernews_producer", env={"SEARCH_KEYWORD": "ai", "POLL_INTERVAL": "0"}
        )
        responses = {
            "https://hacker-news.firebaseio.com/v0/topstories.json": [1],
            "https://hacker-news.firebaseio.com/v0/item/1.json": {"type": "story", "title": "AI article", "by": "a1", "time": 10, "kids": [11]},
            "https://hacker-news.firebaseio.com/v0/item/11.json": {"type": "comment", "text": "Unrelated chatter", "by": "u1", "time": 5},
        }

        def fake(url, timeout=15):
            return responses[url]

        mock_send = run_loop_once(mod, json_get=fake)
        sent_ids = [c.args[2]["comment_id"] for c in mock_send.call_args_list]
        assert sent_ids == ["hn_story_1"]  # comment dropped — keyword absent


# -- NewsAPI ----------------------------------------------------------------


class TestNewsApiEdge:
    def test_article_id_deterministic_and_prefixed(self, import_producer_module):
        """Stable id per URL: news_ + md5(url)[:16]."""
        import hashlib

        mod = import_producer_module("newsapi_producer", env={"NEWSAPI_KEY": "x"})
        url = "https://x.io/a"
        assert mod._article_id(url) == "news_" + hashlib.md5(url.encode()).hexdigest()[:16]
        assert mod._article_id("https://a.io/1") != mod._article_id("https://a.io/2")

    def test_run_rate_limit_status_not_ok(self, import_producer_module):
        """status != "ok" → no articles processed, poll loop survives."""
        mod = import_producer_module(
            "newsapi_producer", env={"NEWSAPI_KEY": "x", "POLL_INTERVAL": "0"}
        )
        with patch.object(
            mod, "_json_get", return_value={"status": "error", "message": "rateLimited"}
        ):
            mock_send = run_loop_once(mod)
        assert mock_send.call_count == 0

    def test_run_parses_articles_dedups_and_falls_back(self, import_producer_module):
        """Articles parsed; duplicates and too-short bodies skipped; bad date → now."""
        mod = import_producer_module(
            "newsapi_producer", env={"NEWSAPI_KEY": "x", "POLL_INTERVAL": "0"}
        )
        now = time.time()
        data = {
            "status": "ok",
            "articles": [
                {
                    "source": {"name": "TechDaily"},
                    "title": "Big news about AI",
                    "description": "Details here",
                    "url": "https://a.com/1",
                    "publishedAt": "2024-01-01T12:00:00Z",
                },
                {  # duplicate of the first URL → skipped
                    "source": {"name": "Mirror"},
                    "title": "Repost of same",
                    "description": "Same url",
                    "url": "https://a.com/1",
                    "publishedAt": "2024-01-01T13:00:00Z",
                },
                {  # body too short → skipped
                    "source": {"name": "Tiny"},
                    "title": "x",
                    "description": "",
                    "url": "https://a.com/3",
                    "publishedAt": "2024-01-01T12:00:00Z",
                },
                {  # bad date → fallback to time.time()
                    "source": {"name": "NoDate"},
                    "title": "Article without a date",
                    "description": "Has a real body worth sending",
                    "url": "https://a.com/4",
                    "publishedAt": "not-a-date",
                },
            ],
        }
        with patch.object(mod, "_json_get", return_value=data):
            mock_send = run_loop_once(mod)

        sent = [c.args[2] for c in mock_send.call_args_list]
        assert len(sent) == 2
        first, fallback = sent
        assert first["comment_id"].startswith("news_")
        assert first["author"] == "TechDaily"
        assert first["created_utc"] == 1704110400.0  # 2024-01-01T12:00:00Z
        assert first["subreddit"] == "news_technology"
        assert fallback["comment_id"].startswith("news_")
        assert fallback["comment_id"] != first["comment_id"]
        assert abs(fallback["created_utc"] - now) < 60  # invalid date → now


# -- RSS ---------------------------------------------------------------------


class TestRssEdge:
    def test_fetch_rss_cdata_and_fields(self, import_producer_module):
        """CDATA stripped, HTML tags stripped, dc:creator used, RFC-2822
        pubDate parsed, link-based id + url/collected_at passthrough."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(SAMPLE_RSS)):
            items = mod._fetch_rss("test_feed", "https://example.com/feed")

        # 3 real items (item 4 has no title AND no description → skipped)
        assert len(items) == 3
        first = items[0]
        assert first["author"] == "alice"
        assert "rich" in first["body"]
        # The <b> tag inside the CDATA description must be stripped, not leaked.
        assert "<b>" not in first["body"]
        assert ">" not in first["body"]
        # ElementTree strips the CDATA wrapper itself — no markers must remain.
        assert "<![CDATA[" not in first["body"]
        assert first["comment_id"].startswith("rss_")
        assert first["created_utc"] == 1719835200.0  # 2024-07-01T12:00:00Z
        assert first["subreddit"] == "rss_test_feed"
        # Source URL + collection timestamp carried through build_record.
        assert first["url"] == "https://example.com/1"
        assert "collected_at" in first
        # description-only item still included (body from description)
        assert items[2]["body"].startswith(". Only description")

    def test_fetch_rss_strips_inline_html(self, import_producer_module):
        """VNExpress/Dân Trí-style <description> with inline <a>/<img> markup
        must yield clean text — no leaked tags in the dashboard feed."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        xml = b"""<?xml version="1.0" encoding="UTF-8"?><rss><channel><item>
          <title>Sao dep nhat the gioi xin loi</title>
          <link>https://vnexpress.net/sao-dep-nhat-5123773.html</link>
          <description><![CDATA[<a href="https://vnexpress.net/x.html"><img src="https://i1.vnecdn.net/a.jpg" ></a>Noi dung tom tat that su cua bai bao nay.]]></description>
        </item></channel></rss>"""
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(xml)):
            items = mod._fetch_rss("VNExpress", "https://vnexpress.net/rss/tin-moi-nhat.rss")

        assert len(items) == 1
        body = items[0]["body"]
        assert "<a href" not in body and "<img" not in body
        assert "vnecdn.net" not in body  # the img URL went with the tag
        assert "Noi dung tom tat that su" in body
        assert items[0]["subreddit"] == "rss_vnexpress"
        assert items[0]["url"] == "https://vnexpress.net/sao-dep-nhat-5123773.html"

    def test_fetch_rss_no_link_omits_url_key(self, import_producer_module):
        """An item with no <link> has no source URL — `url` must be absent
        (build_record omits falsy url so the Kafka payload stays lean)."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        xml = b"""<?xml version="1.0"?><rss><channel>
          <item><title>A sufficiently long article title without link</title>
          <description>Some detail body</description></item>
        </channel></rss>"""
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(xml)):
            items = mod._fetch_rss("d", "https://example.com/feed")
        assert len(items) == 1
        assert "url" not in items[0]

    def test_fetch_rss_missing_pubdate_falls_back(self, import_producer_module):
        """No pubDate → created_utc defaults to now (still valid item)."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        now = time.time()
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(SAMPLE_RSS)):
            items = mod._fetch_rss("test_feed", "https://example.com/feed")
        no_pubdate = items[1]
        assert no_pubdate["comment_id"].startswith("rss_")
        assert abs(no_pubdate["created_utc"] - now) < 60

    def test_fetch_rss_bad_pubdate_falls_back(self, import_producer_module):
        """Garbage pubDate must not crash parsing — falls back to now."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        xml = b"""<?xml version="1.0"?><rss><channel>
          <item><title>Has a title but a broken date</title>
          <link>https://example.com/bad</link>
          <pubDate>not-a-real-date</pubDate></item>
        </channel></rss>"""
        now = time.time()
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(xml)):
            items = mod._fetch_rss("d", "https://example.com/feed")
        assert len(items) == 1
        assert abs(items[0]["created_utc"] - now) < 60

    def test_fetch_rss_item_without_link_uses_title_id(self, import_producer_module):
        """No link → id derived from title."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        xml = b"""<?xml version="1.0"?><rss><channel>
          <item><title>A sufficiently long article title without link</title>
          <description>Some detail body</description></item>
        </channel></rss>"""
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(xml)):
            items = mod._fetch_rss("d", "https://example.com/feed")
        assert len(items) == 1
        import hashlib

        expected = "rss_" + hashlib.md5(
            "A sufficiently long article title without link".encode()
        ).hexdigest()[:16]
        assert items[0]["comment_id"] == expected

    def test_fetch_rss_no_title_and_no_desc_skipped(self, import_producer_module):
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        xml = b"""<?xml version="1.0"?><rss><channel>
          <item><link>https://e.com/9</link></item>
        </channel></rss>"""
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(xml)):
            assert mod._fetch_rss("d", "https://example.com/feed") == []

    def test_fetch_rss_short_body_skipped(self, import_producer_module):
        """title+desc < 20 chars is dropped."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        xml = b"""<?xml version="1.0"?><rss><channel>
          <item><title>Tiny</title><link>https://e.com/5</link></item>
        </channel></rss>"""
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(xml)):
            assert mod._fetch_rss("d", "https://example.com/feed") == []

    def test_fetch_rss_fetch_error_returns_empty(self, import_producer_module):
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(
            mod, "urlopen", side_effect=OSError("connection refused")
        ):
            assert mod._fetch_rss("d", "https://example.com/feed") == []

    def test_fetch_rss_timeout_returns_empty(self, import_producer_module):
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(mod, "urlopen", side_effect=TimeoutError("timed out")):
            assert mod._fetch_rss("d", "https://example.com/feed") == []

    def test_fetch_rss_invalid_xml_returns_empty(self, import_producer_module):
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(b"<<<not xml")):
            assert mod._fetch_rss("d", "https://example.com/feed") == []

    def test_fetch_rss_bad_utf8_bytes_returns_empty(self, import_producer_module):
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1"})
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(b"\xc3\x28")):
            assert mod._fetch_rss("d", "https://example.com/feed") == []

    def test_fetch_rss_respects_max_per_feed(self, import_producer_module):
        """Only MAX_PER_FEED items are kept."""
        mod = import_producer_module("rss_producer", env={"POLL_INTERVAL": "1", "MAX_PER_FEED": "2"})
        xml = b"""<?xml version="1.0"?><rss><channel>
          <item><title>First item with a sufficiently long body</title><link>https://e.com/1</link></item>
          <item><title>Second item with a sufficiently long body</title><link>https://e.com/2</link></item>
          <item><title>Third item with a sufficiently long body</title><link>https://e.com/3</link></item>
        </channel></rss>"""
        with patch.object(mod, "urlopen", side_effect=lambda *a, **k: _FakeResp(xml)):
            items = mod._fetch_rss("d", "https://example.com/feed")
        assert len(items) == 2

    def test_run_dedups_by_comment_id(self, import_producer_module):
        """run(): duplicate comment_id across feeds is sent exactly once."""
        mod = import_producer_module(
            "rss_producer", env={"FEED_URLS": "https://example.com/feed", "POLL_INTERVAL": "0"}
        )
        dup = {"comment_id": "rss_dup", "author": "a", "body": "body body body", "created_utc": 1.0, "subreddit": "rss_x"}
        with patch.object(mod, "_fetch_rss", return_value=[dup, {"comment_id": "rss_new", "author": "b", "body": "another body here", "created_utc": 2.0, "subreddit": "rss_x"}, dup]):
            mock_send = run_loop_once(mod)
        sent_ids = [c.args[2]["comment_id"] for c in mock_send.call_args_list]
        assert sent_ids == ["rss_dup", "rss_new"]

    def test_run_feed_error_survives_poll(self, import_producer_module):
        """_fetch_rss raising (unexpected) is contained per-feed; loop continues."""
        mod = import_producer_module(
            "rss_producer", env={"FEED_URLS": "https://example.com/feed", "POLL_INTERVAL": "0"}
        )
        with patch.object(mod, "_fetch_rss", side_effect=RuntimeError("boom")):
            mock_send = run_loop_once(mod)  # must not raise: feed error is logged, loop exits
        assert mock_send.call_count == 0

    def test_run_bounded_seen(self, import_producer_module):
        """_trim_seen caps the dedup set; the loop calls it after each batch."""
        import src.producers.rss_producer as mod
        assert mod._trim_seen({"a", "b"}, 5) == {"a", "b"}
        trimmed = mod._trim_seen(set("abcdefgh"), 3)
        assert len(trimmed) == 3
        assert trimmed <= set("abcdefgh")

