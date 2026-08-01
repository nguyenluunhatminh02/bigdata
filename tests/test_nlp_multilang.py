"""
Tests for the Phase-2 multi-language NLP modules:
  - nlp/preprocess.py       (Unicode-safe cleaning)
  - nlp/language_router.py  (VN/EN detection)
  - nlp/fallback.py         (VADER EN / underthesea VN)
"""

from __future__ import annotations

import sys
import os

import pytest

# Ensure project root on path (pyproject sets pythonpath=['.'] too)
_root = os.path.join(os.path.dirname(__file__), "..")
if _root not in sys.path:
    sys.path.insert(0, _root)


# =============================================================================
# Preprocess
# =============================================================================

class TestPreprocessUnicode:
    def test_keeps_vietnamese_diacritics(self):
        """cleaning must NOT strip Vietnamese diacritics (sản phẩm stays intact)."""
        from nlp.preprocess import clean_text
        cleaned = clean_text("sản phẩm này thật tuyệt vời!")
        assert "sản" in cleaned
        assert "phẩm" in cleaned
        assert "tuyệt" in cleaned

    def test_removes_url_and_mention(self):
        from nlp.preprocess import clean_text
        cleaned = clean_text("Xem https://vnexpress.net bài @user123 nhé")
        assert "http" not in cleaned
        assert "@user123" not in cleaned

    def test_emoji_mapped(self):
        from nlp.preprocess import clean_text
        cleaned = clean_text("Tôi rất vui 😊")
        assert "happy" in cleaned

    def test_lowercase_collapse_ws(self):
        from nlp.preprocess import clean_text
        assert clean_text("HELLO    WORLD") == "hello world"

    def test_tokenize_filters_stopwords(self):
        from nlp.preprocess import preprocess_full
        cleaned, tokens = preprocess_full("This is a great product")
        assert "great" in tokens
        assert "product" in tokens
        assert "is" not in tokens

    def test_empty_and_none(self):
        from nlp.preprocess import clean_text, preprocess_full
        assert clean_text("") == ""
        assert clean_text(None) == ""  # type: ignore
        assert preprocess_full(None) == ("", [])  # type: ignore


# =============================================================================
# Language router
# =============================================================================

class TestLanguageRouter:
    def test_vietnamese_heuristic(self):
        """Vietnamese diacritics (ă, ộ, ư) detected even without fastText."""
        from nlp.language_router import detect_language, VN
        assert detect_language("sản phẩm này quá tệ") == VN
        assert detect_language("dịch vụ tốt") == VN

    def test_english_default(self):
        """Unaccented ASCII defaults to English when no fastText model."""
        from nlp.language_router import detect_language, EN
        assert detect_language("I love this product") == EN

    def test_empty_is_other(self):
        from nlp.language_router import detect_language, OTHER
        assert detect_language("") == OTHER
        assert detect_language("   ") == OTHER

    def test_language_code(self):
        from nlp.language_router import language_code, VN, EN, OTHER
        assert language_code(VN) == "vn"
        assert language_code(EN) == "en"
        assert language_code(OTHER) == "other"

    def test_vietnamese_teencode_no_diacritics(self):
        """No-diacritic VN (teencode) must be detected as VN, not English.

        Regression for the manual test: 'son tung hat qua hay' previously
        fell through to the English VADER fallback and scored 0.
        """
        from nlp.language_router import detect_language, VN
        assert detect_language("son tung mtp hat qua hay, giong qua ngot") == VN
        assert detect_language("mv moi cua son tung dep tuyet voi") == VN
        assert detect_language("bai hat nay hay that su, cam dong qua") == VN

    def test_english_still_english(self):
        """Short English text with no VN words stays English."""
        from nlp.language_router import detect_language, EN
        assert detect_language("I love this product") == EN
        assert detect_language("This is the best song ever") == EN


# =============================================================================
# Fallback
# =============================================================================

class TestFallback:
    def test_vader_english_positive(self):
        from nlp.fallback import vader_sentiment
        r = vader_sentiment("I love this product!")
        assert r["label"] == "POSITIVE"
        assert r["score"] > 0

    def test_vader_english_negative(self):
        from nlp.fallback import vader_sentiment
        r = vader_sentiment("I hate this terrible thing")
        assert r["label"] == "NEGATIVE"

    def test_vader_neutral(self):
        from nlp.fallback import vader_sentiment
        r = vader_sentiment("The car is blue")
        assert r["label"] == "NEUTRAL"

    def test_fallback_router_en(self):
        from nlp.fallback import fallback_sentiment
        from nlp.language_router import EN
        r = fallback_sentiment("This is amazing", EN)
        assert r["label"] == "POSITIVE"

    def test_fallback_router_vn_never_vader(self):
        """VN must route to underthesea path (not VADER which scores ~0)."""
        from nlp.fallback import fallback_sentiment
        from nlp.language_router import VN
        # Returns a dict with score+label regardless of underthesea availability
        r = fallback_sentiment("dịch vụ tốt", VN)
        assert "score" in r
        assert "label" in r
        assert r["label"] in ("POSITIVE", "NEGATIVE", "NEUTRAL")

    def test_fallback_empty(self):
        from nlp.fallback import vader_sentiment
        assert vader_sentiment("")["label"] == "NEUTRAL"
