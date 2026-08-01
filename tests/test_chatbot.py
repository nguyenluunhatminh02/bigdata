"""
Tests for src/dashboard/chatbot_engine.py

Pure unit tests — no network calls.  Dependency functions (stats_fn, trend_fn,
etc.) are mocked so each test exercises only the chatbot's intent classification,
entity extraction, and response formatting logic.

Run:
    pytest tests/test_chatbot.py -v --tb=short
"""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

from dashboard.chatbot_engine import (
    process_message,
    extract_range_key,
    extract_keyword,
    extract_sentiment_label,
    _is_crawl_command,
)


# =============================================================================
# Helper: default dependency mocks
# =============================================================================


def _make_deps(**overrides):
    """Return a dict of mock dependency functions for process_message.

    Each caller can override individual keys to control what the bot
    "sees" in ES data.
    """
    deps = {
        "stats_fn": MagicMock(
            return_value={
                "total": 100,
                "positive": 40,
                "negative": 30,
                "neutral": 30,
                "avg_score": 0.1,
                "subreddits": {"sub_a": 60, "sub_b": 40},
            }
        ),
        "trend_fn": MagicMock(
            return_value=[
                {
                    "timestamp": "2024-01-01T00:00:00",
                    "avg_score": 0.1,
                    "positive": 10,
                    "negative": 5,
                    "neutral": 5,
                },
                {
                    "timestamp": "2024-01-01T00:00:30",
                    "avg_score": 0.15,
                    "positive": 12,
                    "negative": 3,
                    "neutral": 7,
                },
            ]
        ),
        "comments_fn": MagicMock(
            return_value=[
                {
                    "author": "user1",
                    "body": "Great post!",
                    "sentiment_label": "POSITIVE",
                    "sentiment_score": 0.5,
                    "timestamp": "2024-01-01T00:00:00",
                    "subreddit": "sub_a",
                }
            ]
        ),
        "anomaly_fn": MagicMock(return_value=None),
        "health_fn": MagicMock(return_value={"status": "ok"}),
    }
    deps.update(overrides)
    return deps


# =============================================================================
# 1. process_message — intent routing
# =============================================================================


class TestProcessMessage:
    def test_process_message_greeting(self):
        """'xin chao' triggers the greeting handler."""
        deps = _make_deps()
        result = process_message("xin chào", **deps)
        assert "Xin chào" in result
        assert "help" in result
        # Dependency functions should NOT be called for a greeting
        deps["stats_fn"].assert_not_called()

    def test_process_message_help(self):
        """'help' triggers the help handler."""
        deps = _make_deps()
        result = process_message("help", **deps)
        assert "Sentiment" in result
        assert "Xu hướng" in result
        assert "Tìm kiếm" in result

    def test_process_message_sentiment(self):
        """'sentiment hôm nay' triggers the sentiment_summary handler."""
        deps = _make_deps()
        result = process_message("sentiment hôm nay", **deps)
        assert "Sentiment Summary" in result or "cảm xúc" in result.lower()
        assert "40" in result  # positive count
        assert "30" in result  # negative count
        deps["stats_fn"].assert_called_once()

    def test_process_message_trend(self):
        """'xu huong' triggers the trend handler."""
        deps = _make_deps()
        result = process_message("xu hướng", **deps)
        assert "Xu hướng" in result or "xu huong" in result.lower()
        deps["trend_fn"].assert_called()

    def test_process_message_search(self):
        """'tim AI' triggers the comment_search handler."""
        deps = _make_deps()
        result = process_message("tìm AI", **deps)
        assert "AI" in result
        deps["comments_fn"].assert_called_once()

    def test_process_message_anomaly(self):
        """Message containing 'anomaly' triggers the anomaly handler."""
        deps = _make_deps()
        result = process_message("có anomaly gì không?", **deps)
        assert "bất thường" in result or "Bất thường" in result
        deps["anomaly_fn"].assert_called_once()

    def test_process_message_top_sources(self):
        """'nguon nao nhieu nhat' triggers top_sources."""
        deps = _make_deps()
        result = process_message("nguồn nào nhiều nhất?", **deps)
        assert "Top nguồn" in result
        deps["stats_fn"].assert_called_once()

    def test_process_message_comparison(self):
        """Keyword with 'vs' triggers comparison handler."""
        deps = _make_deps()
        result = process_message("so sánh tìm AI vs Bitcoin", **deps)
        assert "So sánh" in result or "AI vs Bitcoin" in result
        deps["stats_fn"].assert_called()

    def test_process_message_empty(self):
        """Empty/whitespace text returns a default response."""
        result = process_message("")
        assert "nghe rõ" in result or "nghe rõ" in result

        result = process_message("   ")
        assert "nghe rõ" in result

    def test_process_message_crawl(self):
        """Crawl command is detected and delegated to crawl_fn."""
        mock_crawl = MagicMock(return_value={"text": "⏳ Đang crawl AI..."})
        deps = _make_deps(crawl_fn=mock_crawl)
        result = process_message("crawl AI", **deps)
        assert "crawl" in result.lower()
        mock_crawl.assert_called_once_with("crawl AI")

    def test_process_message_crawl_no_text(self):
        """Crawl command returning text=None is handled gracefully."""
        mock_crawl = MagicMock(return_value={"text": None, "type": "crawl_update"})
        deps = _make_deps(crawl_fn=mock_crawl)
        result = process_message("crawl AI", **deps)
        assert result is None

    def test_process_message_unknown_intent(self):
        """Messages matching no intent return the unknown fallback."""
        deps = _make_deps()
        result = process_message("xyzzy flurbo garbanzo", **deps)
        assert "chưa hiểu" in result

    def test_process_message_sentiment_empty_data(self):
        """sentiment_summary with zero total returns a no-data message."""
        deps = _make_deps(
            stats_fn=MagicMock(
                return_value={
                    "total": 0,
                    "positive": 0,
                    "negative": 0,
                    "neutral": 0,
                    "avg_score": 0.0,
                    "subreddits": {},
                }
            )
        )
        result = process_message("sentiment hôm nay", **deps)
        assert "Chưa có dữ liệu" in result


# =============================================================================
# 2. extract_range_key
# =============================================================================


class TestExtractRangeKey:
    def test_extract_range_key_1m(self):
        """'1 phut' / '1 phút' returns '1m'."""
        assert extract_range_key("1 phút") == "1m"
        assert extract_range_key("1 phut") == "1m"
        assert extract_range_key("1p") == "1m"

    def test_extract_range_key_5m(self):
        """'5 phút' returns '5m'."""
        assert extract_range_key("5 phút") == "5m"

    def test_extract_range_key_15m(self):
        """'15 phút' returns '15m'."""
        assert extract_range_key("15 phút") == "15m"

    def test_extract_range_key_1h(self):
        """'1 tieng' / '1 gio' returns '1h'."""
        assert extract_range_key("1 tiếng") == "1h"
        assert extract_range_key("1 tieng") == "1h"
        assert extract_range_key("1 giờ") == "1h"
        assert extract_range_key("1 gio") == "1h"

    def test_extract_range_key_24h(self):
        """'hom nay' / '24h' returns '24h'."""
        assert extract_range_key("hôm nay") == "24h"
        assert extract_range_key("hom nay") == "24h"
        assert extract_range_key("24h") == "24h"

    def test_extract_range_key_all(self):
        """'tuan' / 'thang' / 'tat ca' / 'all' returns 'all'."""
        assert extract_range_key("tuần") == "all"
        assert extract_range_key("tháng") == "all"
        assert extract_range_key("tất cả") == "all"
        assert extract_range_key("all") == "all"

    def test_extract_range_key_default(self):
        """No time mention returns '1h' (default)."""
        assert extract_range_key("") == "1h"
        assert extract_range_key("hello world") == "1h"
        assert extract_range_key("sentiment summary") == "1h"


# =============================================================================
# 3. extract_keyword
# =============================================================================


class TestExtractKeyword:
    def test_extract_keyword_with_quotes(self):
        """Quoted keywords are extracted with quotes removed."""
        result = extract_keyword('tìm "AI và Machine Learning"')
        assert result == "AI và Machine Learning"

    def test_extract_keyword_unquoted(self):
        """Unquoted keyword after trigger word is extracted."""
        result = extract_keyword("tìm Bitcoin")
        assert result == "Bitcoin"

    def test_extract_keyword_with_trigger(self):
        """Keywords following 've', 'noi ve' etc. are extracted."""
        result = extract_keyword("nói về AI")
        assert result == "AI"

    def test_extract_keyword_no_match(self):
        """No trigger word returns empty string."""
        assert extract_keyword("hello world") == ""
        assert extract_keyword("") == ""

    def test_extract_keyword_complex_phrase(self):
        """Multi-word keyword extracted correctly."""
        result = extract_keyword("tìm thị trường chứng khoán")
        assert result == "thị trường chứng khoán"


# =============================================================================
# 4. extract_sentiment_label
# =============================================================================


class TestExtractSentimentLabel:
    def test_extract_sentiment_label_positive(self):
        """'tich cuc' returns POSITIVE."""
        assert extract_sentiment_label("tích cực") == "POSITIVE"
        assert extract_sentiment_label("positive") == "POSITIVE"
        assert extract_sentiment_label("tốt") == "POSITIVE"
        assert extract_sentiment_label("vui") == "POSITIVE"

    def test_extract_sentiment_label_negative(self):
        """'tieu cuc' returns NEGATIVE."""
        assert extract_sentiment_label("tiêu cực") == "NEGATIVE"
        assert extract_sentiment_label("negative") == "NEGATIVE"
        assert extract_sentiment_label("xấu") == "NEGATIVE"
        assert extract_sentiment_label("buồn") == "NEGATIVE"

    def test_extract_sentiment_label_ambiguous(self):
        """If both positive and negative keywords present, return None."""
        assert extract_sentiment_label("tích cực và tiêu cực") is None

    def test_extract_sentiment_label_no_match(self):
        """No sentiment keyword returns None."""
        assert extract_sentiment_label("hello world") is None


# =============================================================================
# 5. _is_crawl_command
# =============================================================================


class TestIsCrawlCommand:
    def test_is_crawl_command(self):
        """Text starting with 'crawl' or 'scrape' is recognized."""
        assert _is_crawl_command("crawl AI") is True
        assert _is_crawl_command("crawl AI 5 bài") is True
        assert _is_crawl_command("scrape https://example.com") is True
        assert _is_crawl_command("/crawl status") is True
        assert _is_crawl_command("/scrape url") is True

    def test_is_crawl_command_negative(self):
        """Regular text without crawl prefixes returns False."""
        assert _is_crawl_command("sentiment hôm nay") is False
        assert _is_crawl_command("help") is False
        assert _is_crawl_command("xin chào") is False
        assert _is_crawl_command("") is False
