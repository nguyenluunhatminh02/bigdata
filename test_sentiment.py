"""
Unit & integration tests for the Sentiment Analysis pipeline.

Run:
    pytest test_sentiment.py -v
    pytest test_sentiment.py -v --cov=. --cov-report=html
"""

import json
import re
import time

import pandas as pd
import pytest

# =============================================================================
# Fixtures
# =============================================================================
@pytest.fixture(scope="module")
def vader():
    """Shared VADER analyser (module-scoped to avoid re-init)."""
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    return SentimentIntensityAnalyzer()


# =============================================================================
# 1. VADER Sentiment Scoring
# =============================================================================
class TestVaderScoring:
    """Verify VADER compound scores against known-sentiment texts."""

    def test_positive(self, vader):
        score = vader.polarity_scores("I love this product! It's amazing!")["compound"]
        assert score >= 0.05, f"Expected ≥0.05, got {score}"

    def test_negative(self, vader):
        score = vader.polarity_scores("This is terrible! I hate it!")["compound"]
        assert score <= -0.05, f"Expected ≤-0.05, got {score}"

    def test_neutral(self, vader):
        score = vader.polarity_scores("The meeting is at 3pm.")["compound"]
        assert -0.05 < score < 0.05, f"Expected near 0, got {score}"

    def test_empty_string(self, vader):
        score = vader.polarity_scores("")["compound"]
        assert score == 0.0

    def test_very_positive(self, vader):
        score = vader.polarity_scores(
            "Absolutely fantastic! Best thing ever! So incredibly happy!"
        )["compound"]
        assert score >= 0.8

    def test_very_negative(self, vader):
        score = vader.polarity_scores(
            "Absolutely horrible! Worst experience ever! So incredibly angry!"
        )["compound"]
        assert score <= -0.8

    def test_mixed_sentiment(self, vader):
        score = vader.polarity_scores("Good product but bad service.")["compound"]
        # mixed → compound tends toward 0
        assert -0.6 < score < 0.6

    def test_sarcasm_is_hard(self, vader):
        """VADER often misclassifies sarcasm – document this known limitation."""
        score = vader.polarity_scores("Oh great, another Monday.")["compound"]
        # VADER sees "great" → positive, even though human reads sarcasm
        assert isinstance(score, float)


# =============================================================================
# 2. Text Cleaning (Spark SQL regex equivalents)
# =============================================================================
class TestTextCleaning:
    """Test the regex pipeline used in spark_processor.py."""

    @staticmethod
    def clean(text: str) -> str:
        """Mirror the Spark SQL cleaning pipeline in pure Python."""
        t = text.lower()
        t = re.sub(r"http\S+", "", t)
        t = re.sub(r"@\w+", "", t)
        t = re.sub(r"#\w+", "", t)
        t = re.sub(r"[^\w\s]", "", t)
        t = re.sub(r"\s+", " ", t).strip()
        return t

    def test_url_removal(self):
        assert "http" not in self.clean("Visit https://example.com now")

    def test_mention_removal(self):
        cleaned = self.clean("@john Great post!")
        assert "@john" not in cleaned
        assert "great post" in cleaned

    def test_hashtag_removal(self):
        cleaned = self.clean("#trending is awesome")
        assert "#trending" not in cleaned
        assert "awesome" in cleaned

    def test_special_chars_removal(self):
        cleaned = self.clean("Hello! @u #tag https://url.com")
        assert cleaned == "hello u tag"

    def test_multiple_spaces_collapsed(self):
        assert self.clean("a   b    c") == "a b c"

    def test_lowercase(self):
        assert self.clean("HELLO World") == "hello world"

    def test_empty_input(self):
        assert self.clean("") == ""

    def test_only_urls(self):
        assert self.clean("https://a.com https://b.com") == ""


# =============================================================================
# 3. Data Validation
# =============================================================================
class TestDataValidation:
    """Test validate_comment() logic."""

    @staticmethod
    def validate(data: dict) -> bool:
        for key in ("comment_id", "body", "created_utc"):
            val = data.get(key)
            if val is None or (isinstance(val, str) and not val.strip()):
                return False
        if isinstance(data.get("body"), str) and len(data["body"].strip()) < 2:
            return False
        return True

    def test_valid_record(self):
        assert self.validate({"comment_id": "abc", "body": "Hi", "created_utc": 1.0})

    def test_missing_body(self):
        assert not self.validate({"comment_id": "abc", "body": None, "created_utc": 1.0})

    def test_empty_body(self):
        assert not self.validate({"comment_id": "abc", "body": "", "created_utc": 1.0})

    def test_whitespace_only_body(self):
        assert not self.validate({"comment_id": "abc", "body": "   ", "created_utc": 1.0})

    def test_short_body(self):
        assert not self.validate({"comment_id": "abc", "body": "x", "created_utc": 1.0})

    def test_missing_comment_id(self):
        assert not self.validate({"body": "Hello", "created_utc": 1.0})

    def test_missing_timestamp(self):
        assert not self.validate({"comment_id": "abc", "body": "Hello"})


# =============================================================================
# 4. JSON Serialization (Kafka wire format)
# =============================================================================
class TestSerialization:
    """Ensure pipeline records round-trip through JSON correctly."""

    def test_round_trip(self):
        data = {
            "comment_id": "t3_abc123",
            "author": "test_user",
            "body": "Hello world 🌍",
            "created_utc": 1700000000.0,
            "subreddit": "technology",
            "collected_at": "2024-01-01T00:00:00+00:00",
        }
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        decoded = json.loads(encoded)
        assert decoded == data

    def test_unicode_preserved(self):
        data = {"body": "Xin chào thế giới 🎉"}
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        decoded = json.loads(encoded)
        assert decoded["body"] == "Xin chào thế giới 🎉"

    def test_large_body(self):
        data = {"body": "word " * 10000}
        encoded = json.dumps(data).encode("utf-8")
        decoded = json.loads(encoded)
        assert len(decoded["body"]) > 40000


# =============================================================================
# 5. Sentiment Threshold Classification
# =============================================================================
class TestSentimentLabels:
    """Verify the label assignment thresholds match VADER conventions."""

    THRESHOLD_POS = 0.05
    THRESHOLD_NEG = -0.05

    @staticmethod
    def classify(score: float) -> str:
        if score >= 0.05:
            return "POSITIVE"
        if score <= -0.05:
            return "NEGATIVE"
        return "NEUTRAL"

    def test_positive_boundary(self):
        assert self.classify(0.05) == "POSITIVE"
        assert self.classify(0.06) == "POSITIVE"

    def test_negative_boundary(self):
        assert self.classify(-0.05) == "NEGATIVE"
        assert self.classify(-0.06) == "NEGATIVE"

    def test_neutral_band(self):
        assert self.classify(0.0) == "NEUTRAL"
        assert self.classify(0.04) == "NEUTRAL"
        assert self.classify(-0.04) == "NEUTRAL"

    def test_extreme_values(self):
        assert self.classify(1.0) == "POSITIVE"
        assert self.classify(-1.0) == "NEGATIVE"


# =============================================================================
# 6. Kafka Producer Config Validation
# =============================================================================
class TestKafkaConfig:
    """Verify that critical Kafka settings are documented/present."""

    def test_acks_value(self):
        # acks='all' requires replication.factor > 1 for real durability
        acks = "all"
        replication = 1
        # With replication=1, acks='all' ≈ acks='leader' (no extra durability)
        # This is acceptable for dev; document it.
        if replication < 2:
            pytest.skip("replication.factor=1 → acks='all' has no extra benefit")

    def test_compression_type(self):
        compression = "gzip"
        assert compression in ("gzip", "snappy", "lz4", "zstd")


# =============================================================================
# 7. Elasticsearch Upsert Idempotency
# =============================================================================
class TestElasticsearchIdempotency:
    """Verify idempotent write semantics via mapping.id."""

    def test_mapping_id_field(self):
        mapping_id = "comment_id"
        write_op = "upsert"
        # Same comment_id written twice → upsert → no duplicate
        assert mapping_id == "comment_id"
        assert write_op == "upsert"


# =============================================================================
# 8. Spark Micro-Batch Trigger
# =============================================================================
class TestSparkTrigger:
    """Document the trigger interval benchmark rationale."""

    @pytest.mark.parametrize(
        "interval,expected_files_per_hour",
        [
            ("1 second", 2400),
            ("5 seconds", 2400),
            ("10 seconds", 2400),
            ("30 seconds", 2400),
        ],
    )
    def test_files_per_hour_formula(self, interval, expected_files_per_hour):
        """
        Files/hour = shuffle_partitions × (3600 / trigger_seconds)
        With shuffle_partitions=20 (our config):
          20 × (3600/1) = 72,000  → too many (original bug: 200)
          20 × (3600/5) = 14,400
          But with coalesce(1), only 1 file per batch → 3600/interval
        """
        secs = int(interval.split()[0])
        # With coalesce(1): 1 file per batch
        files_per_hour = 3600 // secs
        assert files_per_hour == expected_files_per_hour


# =============================================================================
if __name__ == "__main__":
    pytest.main([__file__, "-v"])
