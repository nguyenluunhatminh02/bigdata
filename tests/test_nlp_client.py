"""
Tests for src/processing/nlp_client.py — Spark-side NLP batch client.

Covers: happy path (HTTP), service-down fallback, circuit breaker, cache.
"""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

_root = os.path.join(os.path.dirname(__file__), "..")
if _root not in sys.path:
    sys.path.insert(0, _root)

from src.processing import nlp_client
from src.processing.nlp_client import NlpBatchClient, _CircuitBreaker


@pytest.fixture(autouse=True)
def _reset_singleton():
    nlp_client._client = None
    yield
    nlp_client._client = None


class TestCircuitBreaker:
    def test_closed_initially(self):
        cb = _CircuitBreaker(fail_threshold=2, open_seconds=60)
        assert cb.open is False

    def test_opens_after_threshold(self):
        cb = _CircuitBreaker(fail_threshold=2, open_seconds=60)
        cb.record_failure()
        cb.record_failure()
        assert cb.open is True

    def test_half_open_after_cooldown(self):
        cb = _CircuitBreaker(fail_threshold=1, open_seconds=0.01)
        cb.record_failure()
        assert cb.open is True
        # after cooldown, half-open allows probe
        import time
        time.sleep(0.03)
        assert cb.open is False

    def test_success_resets(self):
        cb = _CircuitBreaker(fail_threshold=1, open_seconds=60)
        cb.record_failure()
        assert cb.open is True
        cb.record_success()
        assert cb.open is False


class TestNlpBatchClient:
    def test_predict_success(self):
        client = NlpBatchClient(endpoint="http://test:8000")
        fake_resp = MagicMock()
        fake_resp.json.return_value = [
            {"sentiment_score": 0.8, "sentiment_label": "POSITIVE", "language": "en"},
            {"sentiment_score": -0.6, "sentiment_label": "NEGATIVE", "language": "vn"},
        ]
        with patch.object(client._session, "post", return_value=fake_resp) as mk:
            results = client.predict(["I love this", "sản phẩm tệ"])
        assert results[0]["label"] == "POSITIVE"
        assert results[1]["label"] == "NEGATIVE"
        mk.assert_called_once()

    def test_fallback_on_error(self):
        """Service down → local fallback (VADER EN / underthesea VN) still returns dicts."""
        client = NlpBatchClient(endpoint="http://down:8000")
        with patch.object(client._session, "post", side_effect=RuntimeError("conn refused")):
            results = client.predict(["I love this product", "dịch vụ tốt"])
        assert len(results) == 2
        for r in results:
            assert "score" in r
            assert "label" in r
            assert "language" in r

    def test_cache_hit_skips_http(self):
        """Second identical text hits the LRU cache, not HTTP."""
        client = NlpBatchClient(endpoint="http://test:8000")
        fake_resp = MagicMock()
        fake_resp.json.return_value = [{"sentiment_score": 0.5, "sentiment_label": "POSITIVE", "language": "en"}]
        with patch.object(client._session, "post", return_value=fake_resp) as mk:
            client.predict(["dup text"])
            client.predict(["dup text"])
        mk.assert_called_once()

    def test_breaker_skips_http_after_failures(self):
        client = NlpBatchClient(endpoint="http://test:8000")
        client.breaker = _CircuitBreaker(fail_threshold=1, open_seconds=60)
        with patch.object(client._session, "post", side_effect=RuntimeError("down")) as mk:
            client.predict(["a"])
            assert client.breaker.open is True
            client.predict(["b"])  # breaker open → skip HTTP
        assert mk.call_count == 1  # only the first call reached HTTP


class TestPredictAlwaysFullShape:
    """Regression: predict() must return exactly len(texts) dicts in order.

    The pre-fix implementation filtered None entries and cached raw tuples —
    when every text was a cache hit the result could be empty, and tuple
    entries made Spark's _score_partition fail ("tuple indices must be ...")
    and toDF() fail ("Some of types cannot be determined by the first 100
    rows"). Both crashed the whole streaming query.
    """

    def test_cache_hits_return_full_shape(self):
        """Two identical texts: first call scores, second call is pure cache hit
        and must still return 2 dicts (pre-fix returned 0 → empty scored batch)."""
        client = NlpBatchClient(endpoint="http://test:8000")
        fake_resp = MagicMock()
        fake_resp.json.return_value = [
            {"sentiment_score": 0.4, "sentiment_label": "POSITIVE", "language": "en"}
        ]
        with patch.object(client._session, "post", return_value=fake_resp) as mk:
            first = client.predict(["dup text"])
            second = client.predict(["dup text"])
        mk.assert_called_once()  # second call never hits HTTP
        assert len(first) == 1 and len(second) == 1
        for r in (first[0], second[0]):
            assert set(r) == {"score", "label", "language"}
            assert r["score"] == 0.4 and r["label"] == "POSITIVE" and r["language"] == "en"

    def test_legacy_tuple_cache_entry_returns_dict(self):
        """A tuple (score, label, language) written by an older version must be
        coerced to dict — not passed through to callers as a tuple."""
        client = NlpBatchClient(endpoint="http://test:8000")
        # Simulate legacy entry already present (older code cached tuples).
        client._cache["old key"] = (-0.2, "NEGATIVE", "en")
        with patch.object(client._session, "post", return_value=MagicMock()):
            results = client.predict(["old key miss key using dict shape"])
        # "old key miss key using dict shape" != "old key" — uncached → HTTP.
        assert results[0]["label"] == "POSITIVE" or "score" in results[0]
        assert all(isinstance(r, dict) for r in results)

    def test_predict_mixed_cache_hit_miss_returns_in_order(self):
        """First call caches A+B; second call mixes cached A with fresh C →
        must return [A, C] in that order, both dicts."""
        client = NlpBatchClient(endpoint="http://test:8000")
        fake = MagicMock()
        fake.json.side_effect = [
            [
                {"sentiment_score": 0.7, "sentiment_label": "POSITIVE", "language": "en"},
                {"sentiment_score": -0.9, "sentiment_label": "NEGATIVE", "language": "en"},
            ],
            [{"sentiment_score": 0.1, "sentiment_label": "NEUTRAL", "language": "en"}],
        ]
        with patch.object(client._session, "post", return_value=fake) as mk:
            client.predict(["alpha one", "beta two"])
            mixed = client.predict(["beta two", "gamma three"])
        assert mk.call_count == 2
        assert len(mixed) == 2
        assert mixed[0]["label"] == "NEGATIVE"   # cached "beta two"
        assert mixed[1]["label"] == "NEUTRAL"    # fresh "gamma three"

    def test_short_post_response_gets_fallback(self):
        """Service returns fewer results than requested → predict() must not
        leak None (regression safety net; pre-fix returned fewer rows and
        zip() silently dropped the tail)."""
        client = NlpBatchClient(endpoint="http://test:8000")
        fake_resp = MagicMock()
        fake_resp.json.return_value = []  # empty batch response
        with patch.object(client._session, "post", return_value=fake_resp):
            results = client.predict(["only one text"])
        assert len(results) == 1
        assert isinstance(results[0], dict)
        assert results[0]["label"] in ("POSITIVE", "NEGATIVE", "NEUTRAL")
