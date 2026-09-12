"""
Tests for src/producers/data_bot.py — multi-source collector.

Strategy: data_bot imports kafka/urlopen at module level but does NOT call
Spark or any network at import. The pure helpers (`_validate_api_key`,
`_send`, RSS/NewsAPI parsing) are tested with monkeypatched urlopen and a
sentinel producer, so no real network or Kafka is touched.
"""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

# Import the module fresh; data_bot's module-level `make_producer` will try
# to construct a KafkaProducer, which is fine as it's lazy (lazy=True).
import src.producers.data_bot as db


class TestValidateApiKey:
    def test_valid_key(self):
        assert db._validate_api_key("NEWSAPI_KEY", "abcdefgh12345678") is True

    def test_empty_key(self):
        assert db._validate_api_key("NEWSAPI_KEY", "") is False

    def test_whitespace_key(self):
        assert db._validate_api_key("NEWSAPI_KEY", "   ") is False

    def test_short_key(self):
        # < 8 chars → invalid
        assert db._validate_api_key("NEWSAPI_KEY", "abc") is False

    def test_placeholder_youtube(self):
        assert db._validate_api_key("YOUTUBE_API_KEY", "your_youtube_api_key_here") is False

    def test_placeholder_newsapi(self):
        assert db._validate_api_key("NEWSAPI_KEY", "your_newsapi_key_here") is False


class TestCollectRss:
    """RSS parsing with mocked urlopen returning a minimal feed."""

    RSS_XML = b"""<?xml version="1.0"?>
<rss version="2.0">
<channel>
  <item>
    <title>Test AI article</title>
    <description>Great content about artificial intelligence today</description>
    <link>https://example.com/ai-article</link>
    <pubDate>Tue, 03 Sep 2026 10:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Short</title>
    <description>Too short desc</description>
    <link>https://example.com/short</link>
  </item>
  <item>
    <title>X</title>
    <description></description>
    <link>https://example.com/no-body</link>
  </item>
</channel>
</rss>"""

    @patch("src.producers.data_bot.urlopen")
    def test_parses_items_and_sends(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.__enter__.return_value.read.return_value = self.RSS_XML
        mock_urlopen.return_value = mock_response

        # Reset shared dedup state so this test is deterministic
        db._seen.clear()
        sent: list[dict] = []

        def fake_send(producer, data):
            sent.append(data)
            return True

        # Iterate one round: collect_rss loops forever; stop after one feed pass
        with patch("src.producers.data_bot.shutdown_requested", side_effect=[False, True]):
            with patch("src.producers.data_bot._send", side_effect=fake_send):
                with patch("src.producers.data_bot.time.sleep"):
                    db.collect_rss()

        # 3 items: 1 valid (long), 1 valid-but-short (still > 20 chars so kept),
        # 1 dropped because title+desc empty → `if not title and not desc` filter
        assert len(sent) == 2
        record = sent[0]
        assert record["comment_id"].startswith("rss_")
        assert record["author"] == "unknown"
        assert "artificial intelligence" in record["body"]
        assert record["subreddit"] == "rss_bbc"
        # pubDate parsed → 2026-09-03T10:00:00Z = 1788429600.0
        assert record["created_utc"] == 1788429600.0

    @patch("src.producers.data_bot.urlopen")
    def test_dedup_same_item(self, mock_urlopen):
        """Same link produces one id; second pass skips it."""
        mock_response = MagicMock()
        mock_response.__enter__.return_value.read.return_value = self.RSS_XML
        mock_urlopen.return_value = mock_response

        db._seen.clear()
        sent_count = 0

        def fake_send(producer, data):
            nonlocal sent_count
            sent_count += 1
            return True

        with patch("src.producers.data_bot.shutdown_requested", side_effect=[False, True]):
            with patch("src.producers.data_bot._send", side_effect=fake_send):
                with patch("src.producers.data_bot.time.sleep"):
                    db.collect_rss()
        # Second pass — dedup means nothing new is sent
        with patch("src.producers.data_bot.shutdown_requested", side_effect=[False, True]):
            with patch("src.producers.data_bot._send", side_effect=fake_send):
                with patch("src.producers.data_bot.time.sleep"):
                    db.collect_rss()

        # First pass sends the 2 valid items, second pass sends 0 (all deduped)
        assert sent_count == 2

    @patch("src.producers.data_bot.urlopen")
    def test_rss_error_continues(self, mock_urlopen):
        """urlopen failure logs error, loop continues (no crash)."""
        mock_urlopen.side_effect = OSError("network down")
        db._seen.clear()

        with patch("src.producers.data_bot.shutdown_requested", side_effect=[False, True]):
            with patch("src.producers.data_bot.time.sleep"):
                db.collect_rss()  # should not raise


class TestCollectHackerNews:
    """HN parsing with mocked topstories + item endpoints."""

    @patch("src.producers.data_bot.urlopen")
    def test_story_and_comments(self, mock_urlopen):
        story = {"id": 1, "type": "story", "title": "Big Data insight", "by": "alice", "time": 1700000000, "kids": [11]}
        comment = {"id": 11, "type": "comment", "text": "Very interesting point", "by": "bob", "time": 1700000001}

        import json

        def fake_urlopen(request, timeout=None):
            """urlopen signature: (request, timeout). Response.read() carries bytes."""
            if request.full_url.endswith("topstories.json"):
                payload = b"[1]"
            elif request.full_url.endswith("item/1.json"):
                payload = json.dumps(story).encode()
            elif request.full_url.endswith("item/11.json"):
                payload = json.dumps(comment).encode()
            else:
                raise AssertionError(f"unexpected url: {request.full_url}")
            resp = MagicMock()
            resp.read.return_value = payload
            return resp

        mock_urlopen.side_effect = fake_urlopen

        db._seen.clear()
        sent: list[dict] = []

        def fake_send(producer, data):
            sent.append(data)
            return True

        with patch("src.producers.data_bot.shutdown_requested", side_effect=[False, True]):
            with patch("src.producers.data_bot._send", side_effect=fake_send):
                with patch("src.producers.data_bot.time.sleep"):
                    db.collect_hackernews()

        ids = {r["comment_id"] for r in sent}
        assert "hn_story_1" in ids
        assert "hn_11" in ids


class TestCollectNewsApi:
    """NewsAPI parsing with mocked response JSON."""

    @patch("src.producers.data_bot.urlopen")
    def test_valid_response_sent(self, mock_urlopen):
        payload = {
            "status": "ok",
            "articles": [
                {
                    "title": "Tesla AI pushes forward",
                    "description": "The company doubles down on AI",
                    "url": "https://example.com/tesla-ai",
                    "source": {"name": "TechDaily"},
                    "publishedAt": "2026-09-03T02:00:00Z",
                },
                {
                    "title": "Tiny",
                    "description": "tiny",
                    "url": "https://example.com/tiny",
                    "source": {"name": "TechDaily"},
                    "publishedAt": "2026-09-03T02:00:00Z",
                },
            ],
        }
        import json
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(payload).encode()
        mock_urlopen.return_value = mock_response

        db._seen.clear()
        sent: list[dict] = []

        def fake_send(producer, data):
            sent.append(data)
            return True

        with patch.dict("os.environ", {"NEWSAPI_KEY": "valid_key_123456"}):
            with patch("src.producers.data_bot.shutdown_requested", side_effect=[False, True]):
                with patch("src.producers.data_bot._send", side_effect=fake_send):
                    with patch("src.producers.data_bot.time.sleep"):
                        db.collect_newsapi()

        # long article sent, short one filtered
        # keyword loop starts at TRENDING_KEYWORDS[0] ("ChatGPT")
        assert len(sent) == 1
        assert sent[0]["comment_id"].startswith("news_")
        assert sent[0]["subreddit"] == "news_chatgpt"

    @patch("src.producers.data_bot.urlopen")
    def test_bad_status_skips(self, mock_urlopen):
        import json
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(
            {"status": "error", "message": "rate limited"}
        ).encode()
        mock_urlopen.return_value = mock_response

        db._seen.clear()

        with patch.dict("os.environ", {"NEWSAPI_KEY": "valid_key_123456"}):
            with patch("src.producers.data_bot.shutdown_requested", side_effect=[False, True]):
                with patch("src.producers.data_bot.time.sleep"):
                    db.collect_newsapi()  # no crash, no send

    def test_no_key_skips(self):
        """No NEWSAPI key → collector returns immediately."""
        db._seen.clear()
        with patch.dict("os.environ", {}, clear=False):
            os.environ.pop("NEWSAPI_KEY", None)
            with patch("src.producers.data_bot.shutdown_requested") as mock_shutdown:
                db.collect_newsapi()
                mock_shutdown.assert_not_called()


class TestSend:
    def test_send_ok(self):
        db._stats.sent = 0
        db._stats.errors = 0
        producer = MagicMock()
        with patch("src.producers.data_bot.send_to_kafka", return_value=True) as mock_send:
            assert db._send(producer, {"comment_id": "x"}) is True
        assert db._stats.sent == 1
        assert db._stats.errors == 0

    def test_send_fail(self):
        db._stats.sent = 0
        db._stats.errors = 0
        producer = MagicMock()
        with patch("src.producers.data_bot.send_to_kafka", return_value=False) as mock_send:
            assert db._send(producer, {"comment_id": "x"}) is False
        assert db._stats.sent == 0
        assert db._stats.errors == 1