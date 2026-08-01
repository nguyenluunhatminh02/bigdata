"""
Phase-3 consistency test: Spark cleaning MUST equal FastAPI cleaning.

Both pipelines import the SAME canonical cleaner (nlp.preprocess). This test
verifies that on a mixed VN/EN corpus the output is byte-identical to what the
FastAPI service produces, and that Vietnamese diacritics survive cleaning.
"""

from __future__ import annotations

import os
import sys

import pytest

_root = os.path.join(os.path.dirname(__file__), "..")
if _root not in sys.path:
    sys.path.insert(0, _root)

from nlp.preprocess import clean_text, tokenize, preprocess_full


MIXED_CORPUS = [
    "I absolutely LOVE this product! 😍 https://example.com @user",
    "sản phẩm này thật tuyệt vời, rất hài lòng!",
    "Dịch vụ quá tệ, tôi sẽ không quay lại 😡",
    "Check out #AI and #ML trends right now",
    "The car is blue and very fast.",
    "điện thoại mới mua bị lỗi nặng quá!!!",
]


class TestCleanerConsistency:
    def test_clean_is_unicode_safe(self):
        """VN diacritics must survive cleaning (NOT stripped like [^a-zA-Z\\s])."""
        cleaned = clean_text("sản phẩm này thật tuyệt vời")
        assert "sản" in cleaned
        assert "phẩm" in cleaned
        assert "tuyệt" in cleaned

    def test_clean_matches_service_path(self):
        """The FastAPI service calls nlp.preprocess.preprocess_full — assert parity."""
        from nlp.sentiment_service import _preprocess_response
        from nlp.sentiment_service import TextRequest

        for text in MIXED_CORPUS:
            req = TextRequest(body=text)
            # Build a response via the service path (fallback score is irrelevant here)
            resp = _preprocess_response(req, score=0.0, label="NEUTRAL")
            expected_cleaned, expected_tokens = preprocess_full(text)
            assert resp.cleaned_body == expected_cleaned, f"clean mismatch for {text!r}"
            assert resp.filtered_words == expected_tokens, f"tokens mismatch for {text!r}"

    def test_urls_mentions_hashtags_removed(self):
        cleaned = clean_text("Hi @bob https://t.co/x #tag")
        assert "@bob" not in cleaned
        assert "http" not in cleaned
        assert "#tag" not in cleaned

    def test_emoji_normalized(self):
        cleaned = clean_text("Tôi vui quá 😊❤️")
        assert "happy" in cleaned
        assert "love" in cleaned

    def test_tokenize_filters_stopwords(self):
        _, tokens = preprocess_full("This is a great and wonderful product")
        assert "great" in tokens
        assert "wonderful" in tokens
        assert "is" not in tokens
        assert "a" not in tokens

    def test_empty_input(self):
        assert preprocess_full("") == ("", [])
        assert preprocess_full(None) == ("", [])  # type: ignore
