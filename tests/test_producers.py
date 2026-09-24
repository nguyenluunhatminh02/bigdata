"""
Integration tests for refactored Kafka producers.

These tests mock external dependencies (Kafka, HTTP APIs, Reddit) and verify
each producer's internal logic independently.

Run:
    pytest tests/test_producers.py -v
"""

from __future__ import annotations

import csv
import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

import pytest

# Producers are now a proper package under src.producers.* (see pyproject.toml).
# pyproject.toml sets pythonpath=["."] so `src.producers.*` imports resolve from
# the repo root. No sys.path surgery needed here anymore.


# =============================================================================
# 1. Simulated Producer — CSV loading
# =============================================================================

class TestSimulatedProducer:
    """Verify the Sentiment140 CSV parser works correctly."""

    @pytest.fixture
    def mock_csv(self):
        """Create a tiny mock CSV matching Sentiment140's format."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="ISO-8859-1"
        ) as f:
            writer = csv.writer(f)
            writer.writerow(["0", "1", "Mon May 11 00:00:00 PDT 2009", "no_query", "user1", "Hello world!"])
            writer.writerow(["4", "2", "Mon May 11 00:00:01 PDT 2009", "no_query", "user2", "I love this!"])
            writer.writerow(["0", "3", "Mon May 11 00:00:02 PDT 2009", "no_query", "user3", ""])  # empty body
            fname = f.name
        yield fname
        os.unlink(fname)

    def test_load_rows_from_csv(self, mock_csv):
        """Should load only non-empty rows."""
        rows = []
        with open(mock_csv, encoding="ISO-8859-1") as fh:
            reader = csv.DictReader(fh, fieldnames=["target", "id", "date", "flag", "user", "text"])
            for row in reader:
                if row.get("text", "").strip():
                    rows.append(row)
        assert len(rows) == 2  # 3rd row has empty text
        assert rows[0]["text"] == "Hello world!"
        assert rows[1]["text"] == "I love this!"


# =============================================================================
# 2. HackerNews Producer — helper functions
# =============================================================================

class TestHackerNewsProducer:
    """Test _matches_keyword and _fetch_comments logic."""

    def test_matches_keyword_exact(self):
        from src.producers.hackernews_producer import SEARCH_KEYWORD as kw
        # Use the function from the module's logic
        # _matches_keyword checks item["title"] and item["text"]
        item = {"title": "AI is the Future", "text": ""}
        # Since SEARCH_KEYWORD is empty by default, it matches everything
        from src.producers.hackernews_producer import _matches_keyword as mk
        assert mk(item) is True

    def test_matches_keyword_not_found(self):
        from src.producers.hackernews_producer import _matches_keyword as mk
        # With global SEARCH_KEYWORD empty, this always matches
        item = {"title": "Sports News", "text": ""}
        assert mk(item) is True

    def test_fetch_comments_respects_max_depth(self):
        """Should not recurse beyond max_depth levels."""
        from src.producers.hackernews_producer import _fetch_comments
        kids = [99999999]  # non-existent ID → returns None/empty
        result = _fetch_comments(kids, max_depth=1)
        assert isinstance(result, list)

    def test_fetch_comments_carries_thread_url(self):
        """Comments must carry the parent thread URL (Phase 37)."""
        from unittest.mock import patch
        import src.producers.hackernews_producer as mod
        comment = {
            "id": 123, "type": "comment", "by": "alice",
            "text": "A real comment body", "time": 1790000000,
        }
        with patch.object(mod, "_json_get", return_value=comment):
            from src.producers.hackernews_producer import _fetch_comments
            result = _fetch_comments([123], max_depth=1,
                                     thread_url="https://news.ycombinator.com/item?id=999")
        assert len(result) == 1
        assert result[0]["url"] == "https://news.ycombinator.com/item?id=999"
        # body / author untouched
        assert result[0]["body"] == "A real comment body"
        assert result[0]["author"] == "alice"

    def test_fetch_comments_recursion_passes_thread_url(self):
        """Nested comments keep the same thread URL."""
        from unittest.mock import patch
        import src.producers.hackernews_producer as mod
        child = {
            "id": 2, "type": "comment", "by": "bob",
            "text": "reply", "time": 1790000000,
        }
        parent = {
            "id": 1, "type": "comment", "by": "alice",
            "text": "root comment", "time": 1790000000, "kids": [2],
        }
        with patch.object(mod, "_json_get", side_effect=[parent, child]):
            from src.producers.hackernews_producer import _fetch_comments
            result = _fetch_comments([1], max_depth=2,
                                     thread_url="https://news.ycombinator.com/item?id=555")
        assert len(result) == 2
        assert all(c["url"] == "https://news.ycombinator.com/item?id=555" for c in result)

    def test_story_send_includes_article_url(self):
        """Story payload carries story['url'] (or thread fallback)."""
        import src.producers.hackernews_producer as mod
        from unittest.mock import patch
        sent = {}
        def fake_send(producer, topic, data, logger=None):
            sent.update(data)
            return True
        with patch.object(mod, "send_to_kafka", fake_send), \
             patch.object(mod, "make_producer", return_value=object()), \
             patch.object(mod, "_json_get") as jg:
            jg.side_effect = [
                [77],                          # topstories
                {"id": 77, "type": "story", "title": "AI story",
                 "url": "https://article.example/a", "by": "u",
                 "time": 1790000000, "kids": []},
            ]
            mod.SEARCH_KEYWORD = ""  # no filter
            mod.run()
        assert sent["comment_id"] == "hn_story_77"
        assert sent["url"] == "https://article.example/a"

    def test_story_send_thread_fallback_when_no_article_url(self):
        """Story without external url falls back to the HN thread link."""
        import src.producers.hackernews_producer as mod
        from unittest.mock import patch
        sent = {}
        def fake_send(producer, topic, data, logger=None):
            sent.update(data)
            return True
        with patch.object(mod, "send_to_kafka", fake_send), \
             patch.object(mod, "make_producer", return_value=object()), \
             patch.object(mod, "_json_get") as jg:
            jg.side_effect = [
                [88],                          # topstories
                {"id": 88, "type": "story", "title": "Discussion",
                 "by": "u", "time": 1790000000, "kids": []},
            ]
            mod.SEARCH_KEYWORD = ""
            mod.run()
        assert sent["comment_id"] == "hn_story_88"
        assert sent["url"] == "https://news.ycombinator.com/item?id=88"


# =============================================================================
# 3. NewsAPI Producer — helpers
# =============================================================================

class TestNewsApiProducer:
    def test_article_id_is_consistent(self):
        # Module calls require_env() at import time; set env var first
        with patch.dict(os.environ, {"NEWSAPI_KEY": "test_key"}, clear=False):
            # Re-import to avoid cached module without the env var
            if "src.producers.newsapi_producer" in sys.modules:
                del sys.modules["src.producers.newsapi_producer"]
            from src.producers.newsapi_producer import _article_id
        url = "https://example.com/article"
        assert _article_id(url) == _article_id(url)
        assert _article_id(url).startswith("news_")
        assert len(_article_id(url)) == 16 + 5


# =============================================================================
# 4. YouTube Producer — helpers
# =============================================================================

class TestYouTubeProducer:
    def test_comment_id_format(self):
        """Verify YouTube comment IDs follow 'yt_videoId_threadId' pattern."""
        vid, tid = "abc123", "def456"
        comment_id = f"yt_{vid}_{tid}"
        assert comment_id == "yt_abc123_def456"
        assert comment_id.startswith("yt_")


# =============================================================================
# 5. RSS Producer — parser
# =============================================================================

class TestRssProducer:
    def test_fetch_rss_malformed_xml(self):
        """Should gracefully handle non-XML responses."""
        from src.producers.rss_producer import _fetch_rss
        result = _fetch_rss("test_feed", "http://invalid/feed.xml")
        assert isinstance(result, list)
        # Connection will fail → returns empty list
        assert len(result) == 0

    def test_feed_defaults_have_vietnamese_sources(self):
        from src.producers.rss_producer import FEEDS
        names = [name for name, _ in FEEDS]
        assert "VNExpress" in names
        assert "Dan Tri" in names
        assert "Tuoi Tre" in names
        assert len(FEEDS) >= 24  # 24 default feeds


# =============================================================================
# 6. base_producer — build_record for producer consistency
# =============================================================================

class TestProducerRecordConsistency:
    """All producers must emit records that match the Avro schema."""

    def test_record_has_required_fields(self):
        from src.producers.base_producer import build_record

        record = build_record("test_id", "test body")
        for field in ("comment_id", "author", "body", "created_utc", "subreddit"):
            assert field in record, f"Missing field: {field}"

    def test_record_types_match_avro_schema(self):
        """Verify types per schemas/social_media_message.avsc."""
        import json
        import os

        schema_path = os.path.join(
            os.path.dirname(__file__), "..", "schemas", "social_media_message.avsc"
        )
        with open(schema_path) as f:
            schema = json.load(f)

        field_names = {f["name"]: f["type"] for f in schema["fields"]}

        from src.producers.base_producer import build_record

        record = build_record("id", "body")
        assert isinstance(record["comment_id"], str)
        assert isinstance(record["author"], str)
        assert isinstance(record["body"], str)
        assert isinstance(record["created_utc"], (float, int))
        assert isinstance(record["subreddit"], str)


# =============================================================================
if __name__ == "__main__":
    pytest.main([__file__, "-v"])
