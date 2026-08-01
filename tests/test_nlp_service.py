"""
Tests for nlp/sentiment_service.py — NLP Sentiment Analysis Microservice.

Tests cover text preprocessing (emoji normalization, URL removal, stopword
filtering) and sentiment scoring (VADER) in isolation, plus the FastAPI
endpoint structure via TestClient.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest

# =============================================================================
# Fixtures — mock FastAPI / nltk for unit tests, keep real VADER for scoring
# =============================================================================

try:
    from fastapi.testclient import TestClient

    _HAS_FASTAPI = True
except (ImportError, ModuleNotFoundError):
    _HAS_FASTAPI = False

# VADER via nltk is available in this environment — use it for real scoring
try:
    from nltk.sentiment.vader import SentimentIntensityAnalyzer

    _HAS_VADER = True
except (ImportError, ModuleNotFoundError):
    _HAS_VADER = False


# =============================================================================
# Preprocessing Tests
# =============================================================================


class TestPreprocessing:
    """Test the preprocess_text function logic."""

    # Reference stopwords set from the service
    STOPWORDS = set([
        'a', 'about', 'above', 'after', 'again', 'against', 'all', 'am', 'an',
        'and', 'any', 'are', "aren't", 'as', 'at', 'be', 'because', 'been',
        'before', 'being', 'below', 'between', 'both', 'but', 'by', "can't",
        'cannot', 'could', "couldn't", 'did', "didn't", 'do', 'does', "doesn't",
        'doing', "don't", 'down', 'during', 'each', 'few', 'for', 'from',
        'further', 'had', "hadn't", 'has', "hasn't", 'have', "haven't", 'having',
        'he', "he'd", "he'll", "he's", 'her', 'here', "here's", 'hers', 'herself',
        'him', 'himself', 'his', 'how', "how's", 'i', "i'd", "i'll", "i'm",
        "i've", 'if', 'in', 'into', 'is', "isn't", 'it', "it's", 'its', 'itself',
        "let's", 'me', 'more', 'most', "mustn't", 'my', 'myself', 'no', 'nor',
        'not', 'of', 'off', 'on', 'once', 'only', 'or', 'other', 'ought', 'our',
        'ours', 'ourselves', 'out', 'over', 'own', 'same', "shan't", 'she',
        "she'd", "she'll", "she's", 'should', "shouldn't", 'so', 'some', 'such',
        'than', 'that', "that's", 'the', 'their', 'theirs', 'them', 'themselves',
        'then', 'there', "there's", 'these', 'they', "they'd", "they'll",
        "they're", "they've", 'this', 'those', 'through', 'to', 'too', 'under',
        'until', 'up', 'very', 'was', "wasn't", 'we', "we'd", "we'll", "we're",
        "we've", 'were', "weren't", 'what', "what's", 'when', "when's", 'where',
        "where's", 'which', 'while', 'who', "who's", 'whom', 'why', "why's",
        'with', "won't", 'would', "wouldn't", 'you', "you'd", "you'll", "you're",
        "you've", 'your', 'yours', 'yourself', 'yourselves',
        'http', 'https', 'com', 'twitter', 'reddit', 'sub', 'user', 'amp', 'rt',
    ])

    EMOJI_MAP = {
        '😊': ' happy ', '😃': ' happy ', '😄': ' happy ', '😍': ' love ',
        '🥰': ' love ', '❤️': ' love ', '👍': ' good ', '🔥': ' awesome ',
        '✨': ' great ', '🎉': ' celebrate ', '😭': ' sad ', '😢': ' sad ',
        '😡': ' angry ', '🤬': ' angry ', '💔': ' heartbroken ', '👎': ' bad ',
        '💩': ' terrible ', '🤮': ' disgusting ', '🤡': ' foolish ',
    }

    @staticmethod
    def preprocess_text(text: str) -> tuple:
        """Replicate the service's preprocess_text for isolated testing."""
        if not text:
            return "", []

        import re

        # 1. Emoji Handling
        emoji_map = {
            '😊': ' happy ', '😃': ' happy ', '😄': ' happy ', '😍': ' love ',
            '🥰': ' love ', '❤️': ' love ', '👍': ' good ', '🔥': ' awesome ',
            '✨': ' great ', '🎉': ' celebrate ', '😭': ' sad ', '😢': ' sad ',
            '😡': ' angry ', '🤬': ' angry ', '💔': ' heartbroken ', '👎': ' bad ',
            '💩': ' terrible ', '🤮': ' disgusting ', '🤡': ' foolish ',
        }
        for emoji_char, replacement in emoji_map.items():
            text = text.replace(emoji_char, replacement)

        # 2. Remove URLs and User Mentions
        text = re.sub(r'http[s]?://\S+', '', text)
        text = re.sub(r'@\w+', '', text)

        # 3. Clean special characters & normalize spaces
        cleaned = re.sub(r'[^a-zA-Z\s]', ' ', text).lower()
        cleaned = re.sub(r'\s+', ' ', cleaned).strip()

        # 4. Tokenize & Stopwords Filter
        stopwords = set([
            'a', 'about', 'above', 'after', 'again', 'against', 'all', 'am', 'an',
            'and', 'any', 'are', "aren't", 'as', 'at', 'be', 'because', 'been',
            'before', 'being', 'below', 'between', 'both', 'but', 'by', "can't",
            'cannot', 'could', "couldn't", 'did', "didn't", 'do', 'does', "doesn't",
            'doing', "don't", 'down', 'during', 'each', 'few', 'for', 'from',
            'further', 'had', "hadn't", 'has', "hasn't", 'have', "haven't", 'having',
            'he', "he'd", "he'll", "he's", 'her', 'here', "here's", 'hers', 'herself',
            'him', 'himself', 'his', 'how', "how's", 'i', "i'd", "i'll", "i'm",
            "i've", 'if', 'in', 'into', 'is', "isn't", 'it', "it's", 'its', 'itself',
            "let's", 'me', 'more', 'most', "mustn't", 'my', 'myself', 'no', 'nor',
            'not', 'of', 'off', 'on', 'once', 'only', 'or', 'other', 'ought', 'our',
            'ours', 'ourselves', 'out', 'over', 'own', 'same', "shan't", 'she',
            "she'd", "she'll", "she's", 'should', "shouldn't", 'so', 'some', 'such',
            'than', 'that', "that's", 'the', 'their', 'theirs', 'them', 'themselves',
            'then', 'there', "there's", 'these', 'they', "they'd", "they'll",
            "they're", "they've", 'this', 'those', 'through', 'to', 'too', 'under',
            'until', 'up', 'very', 'was', "wasn't", 'we', "we'd", "we'll", "we're",
            "we've", 'were', "weren't", 'what', "what's", 'when', "when's", 'where',
            "where's", 'which', 'while', 'who', "who's", 'whom', 'why', "why's",
            'with', "won't", 'would', "wouldn't", 'you', "you'd", "you'll", "you're",
            "you've", 'your', 'yours', 'yourself', 'yourselves',
            'http', 'https', 'com', 'twitter', 'reddit', 'sub', 'user', 'amp', 'rt',
        ])
        tokens = [w for w in cleaned.split() if len(w) > 2 and w not in stopwords]

        return cleaned, tokens

    # ── Emoji ──────────────────────────────────────────────────────────

    def test_preprocess_text_emoji(self):
        """Emoji characters are converted to text equivalents."""
        cleaned, tokens = self.preprocess_text("I 😍 this")
        assert "love" in cleaned
        assert "love" in tokens

    def test_preprocess_text_emoji_multiple(self):
        """Multiple emojis are all converted."""
        cleaned, tokens = self.preprocess_text("😊🔥🎉")
        assert "happy" in cleaned
        assert "awesome" in cleaned
        assert "celebrate" in cleaned

    def test_preprocess_text_emoji_negative(self):
        """Negative emojis are converted accordingly."""
        cleaned, tokens = self.preprocess_text("That is 😡")
        assert "angry" in cleaned

    # ── URLs ───────────────────────────────────────────────────────────

    def test_preprocess_text_url(self):
        """URLs are removed from the text."""
        cleaned, tokens = self.preprocess_text("Check https://example.com/page for info")
        assert "http" not in cleaned
        assert "check" in cleaned  # "Check" -> "check", len>2 and not stopword
        assert "info" in cleaned

    def test_preprocess_text_url_https(self):
        """HTTPS URLs are also removed."""
        cleaned, _ = self.preprocess_text("Visit https://test.com/path?q=1")
        assert "https" not in cleaned

    def test_preprocess_text_url_no_protocol(self):
        """URL-like trailing tokens with http prefix get removed."""
        cleaned, _ = self.preprocess_text("Text http://bit.ly/abc123 more")
        assert "http" not in cleaned

    # ── Mentions ───────────────────────────────────────────────────────

    def test_preprocess_text_mentions(self):
        """@mentions are removed from the text."""
        cleaned, tokens = self.preprocess_text("Hello @user123 how are you")
        assert "@user123" not in cleaned
        assert "hello" in tokens

    def test_preprocess_text_mentions_only(self):
        """Text consisting only of @mentions becomes empty."""
        cleaned, tokens = self.preprocess_text("@user @someone_else")
        assert cleaned == "" or "user" not in cleaned

    # ── Stopwords ──────────────────────────────────────────────────────

    def test_preprocess_text_stopwords(self):
        """Common stopwords are filtered from the token list."""
        _, tokens = self.preprocess_text("This is a very good product")
        assert "this" not in tokens
        assert "is" not in tokens
        assert "a" not in tokens
        assert "very" not in tokens
        assert "good" in tokens
        assert "product" in tokens

    def test_preprocess_text_stopwords_only(self):
        """Text consisting only of stopwords produces no tokens."""
        _, tokens = self.preprocess_text("the and of to a in")
        assert len(tokens) == 0

    # ── Special Characters ─────────────────────────────────────────────

    def test_preprocess_text_special_chars(self):
        """Special characters (punctuation, digits) are cleaned out."""
        cleaned, _ = self.preprocess_text("Hello!!! Check out item#1 (urgent) @ $100")
        # Only letters and spaces remain
        assert "!" not in cleaned
        assert "#" not in cleaned
        assert "(" not in cleaned
        assert "$" not in cleaned
        assert "100" not in cleaned
        assert "hello" in cleaned
        assert "check" in cleaned
        assert "urgent" in cleaned

    def test_preprocess_text_special_chars_only(self):
        """Text with only special chars becomes empty."""
        cleaned, tokens = self.preprocess_text("!!! @#$% ^&*()")
        assert cleaned == ""
        assert tokens == []

    # ── Edge Cases ─────────────────────────────────────────────────────

    def test_preprocess_text_empty(self):
        """Empty input returns empty tuple."""
        cleaned, tokens = self.preprocess_text("")
        assert cleaned == ""
        assert tokens == []

    def test_preprocess_text_none(self):
        """None input returns empty tuple."""
        cleaned, tokens = self.preprocess_text(None)  # type: ignore
        assert cleaned == ""
        assert tokens == []

    def test_preprocess_text_case_normalization(self):
        """Text is lowercased."""
        cleaned, _ = self.preprocess_text("HELLO WORLD")
        assert cleaned == "hello world"

    def test_preprocess_text_word_min_length(self):
        """Words shorter than 3 characters are removed."""
        _, tokens = self.preprocess_text("I am a ok guy")
        assert "i" not in tokens
        assert "am" not in tokens
        assert "a" not in tokens
        assert "ok" not in tokens
        assert "guy" in tokens

    def test_preprocess_text_extra_spaces(self):
        """Extra whitespace is collapsed."""
        cleaned, _ = self.preprocess_text("hello    world   test")
        assert cleaned == "hello world test"


# =============================================================================
# VADER Sentiment Analysis Tests
# =============================================================================


@pytest.mark.skipif(not _HAS_VADER, reason="VADER (nltk) not available")
class TestAnalyzeSentiment:
    """Test the analyze_sentiment function logic."""

    @staticmethod
    def analyze_sentiment(text: str) -> tuple:
        """Replicate the service's analyze_sentiment for isolated testing."""
        if not text.strip():
            return 0.0, "NEUTRAL"
        analyzer = SentimentIntensityAnalyzer()
        scores = analyzer.polarity_scores(text)
        compound = scores["compound"]
        if compound >= 0.05:
            label = "POSITIVE"
        elif compound <= -0.05:
            label = "NEGATIVE"
        else:
            label = "NEUTRAL"
        return compound, label

    def test_analyze_sentiment_positive(self):
        """Positive text gets score >= 0.05 and POSITIVE label."""
        score, label = self.analyze_sentiment("I love this! It is amazing and wonderful!")
        assert score >= 0.05, f"Expected >= 0.05, got {score}"
        assert label == "POSITIVE"

    def test_analyze_sentiment_negative(self):
        """Negative text gets score <= -0.05 and NEGATIVE label."""
        score, label = self.analyze_sentiment("I hate this! It is terrible and awful!")
        assert score <= -0.05, f"Expected <= -0.05, got {score}"
        assert label == "NEGATIVE"

    def test_analyze_sentiment_neutral(self):
        """Neutral text gets score between -0.05 and 0.05 and NEUTRAL label."""
        score, label = self.analyze_sentiment("The car is blue")
        assert -0.05 < score < 0.05, f"Expected neutral (-0.05..0.05), got {score}"
        assert label == "NEUTRAL"

    def test_analyze_sentiment_empty(self):
        """Empty/whitespace text returns 0.0, NEUTRAL."""
        score, label = self.analyze_sentiment("")
        assert score == 0.0
        assert label == "NEUTRAL"

    def test_analyze_sentiment_whitespace(self):
        """Whitespace-only text returns 0.0, NEUTRAL."""
        score, label = self.analyze_sentiment("   ")
        assert score == 0.0
        assert label == "NEUTRAL"


# =============================================================================
# FastAPI Endpoint Tests (via TestClient)
# =============================================================================


@pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI / TestClient not available")
class TestHealthEndpoint:
    """Test the /health GET endpoint."""

    def test_health_endpoint(self):
        """Health check returns correct structure."""
        from fastapi.testclient import TestClient
        from nlp.sentiment_service import app

        client = TestClient(app)
        response = client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "service" in data
        assert "version" in data
        assert "engine" in data


@pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI / TestClient not available")
class TestPredictEndpoint:
    """Test the /predict POST endpoint."""

    def test_predict_sentiment_payload(self):
        """Full predict response has the correct structure."""
        from fastapi.testclient import TestClient
        from nlp.sentiment_service import app

        client = TestClient(app)
        response = client.post("/predict", json={
            "body": "I love this product! It is really amazing and wonderful.",
            "comment_id": "abc123",
            "author": "test_user",
            "subreddit": "test_sub",
            "created_utc": 1234567890.0,
        })

        assert response.status_code == 200
        data = response.json()

        # Response structure matches SentimentResponse model
        assert data["comment_id"] == "abc123"
        assert data["author"] == "test_user"
        assert data["subreddit"] == "test_sub"
        assert "body" in data
        assert "cleaned_body" in data
        assert "filtered_words" in data
        assert isinstance(data["filtered_words"], list)
        assert "word_cloud_text" in data
        assert "sentiment_score" in data
        assert isinstance(data["sentiment_score"], float)
        assert "sentiment_label" in data
        assert data["sentiment_label"] in ("POSITIVE", "NEGATIVE", "NEUTRAL")

    def test_predict_defaults(self):
        """Default values are used when optional fields are omitted."""
        from fastapi.testclient import TestClient
        from nlp.sentiment_service import app

        client = TestClient(app)
        response = client.post("/predict", json={
            "body": "Hello world",
        })

        assert response.status_code == 200
        data = response.json()
        assert data["comment_id"] == "unknown"
        assert data["author"] == "anonymous"
        assert data["subreddit"] == "general"


@pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI / TestClient not available")
class TestBatchPredictEndpoint:
    """Test the /batch_predict POST endpoint."""

    def test_batch_predict(self):
        """Multiple items are processed and returned."""
        from fastapi.testclient import TestClient
        from nlp.sentiment_service import app

        client = TestClient(app)
        response = client.post("/batch_predict", json=[
            {"body": "I love this!", "comment_id": "1"},
            {"body": "I hate this!", "comment_id": "2"},
            {"body": "The car is blue", "comment_id": "3"},
        ])

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 3

        # Each item has the full response structure
        for item in data:
            assert "comment_id" in item
            assert "sentiment_score" in item
            assert "sentiment_label" in item
            assert "cleaned_body" in item
            assert "filtered_words" in item

        # Sentiment labels match expected polarity
        assert data[0]["sentiment_label"] == "POSITIVE"
        assert data[1]["sentiment_label"] == "NEGATIVE"
        assert data[2]["sentiment_label"] == "NEUTRAL"

    def test_batch_predict_empty(self):
        """Empty batch list returns empty list."""
        from fastapi.testclient import TestClient
        from nlp.sentiment_service import app

        client = TestClient(app)
        response = client.post("/batch_predict", json=[])

        assert response.status_code == 200
        assert response.json() == []


# =============================================================================
# if __name__ == "__main__":
# =============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
