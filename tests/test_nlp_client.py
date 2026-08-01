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
