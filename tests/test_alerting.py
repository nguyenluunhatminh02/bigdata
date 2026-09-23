"""
Tests for the consolidated alerting daemon: src/alerting/sentiment_alert.py.

Covers: es_query parsing, process_alert_check threshold logic, webhook dispatch.
All ES calls are mocked via urlopen.
"""

from __future__ import annotations

import json
import os
import sys
import time
from unittest.mock import MagicMock, patch

import pytest

# ── Path setup ────────────────────────────────────────────────────────────────
_root = os.path.join(os.path.dirname(__file__), "..")
_src = os.path.join(_root, "src")
for _p in [_src, _root]:
    if _p not in sys.path:
        sys.path.insert(0, _p)


# Consolidated alerting daemon (was sentiment_alert.py + alert_service.py)
import src.alerting.sentiment_alert as _as
from src.alerting.sentiment_alert import es_query as sa_es_query
from src.alerting.sentiment_alert import (
    NEG_THRESHOLD,
    WINDOW_SECONDS,
    ES_URL,
    INDEX,
)


# =============================================================================
# 1. es_query — ES aggregation parsing
# =============================================================================


class TestSentimentAlertEsQuery:
    def test_es_query(self):
        """Mock ES response and verify query parsing."""
        es_data = {
            "aggregations": {
                "total": {"value": 50},
                "labels": {
                    "buckets": [
                        {"key": "NEGATIVE", "doc_count": 15},
                        {"key": "POSITIVE", "doc_count": 25},
                        {"key": "NEUTRAL", "doc_count": 10},
                    ]
                },
            }
        }
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps(es_data).encode()

        with patch("src.alerting.sentiment_alert.urlopen", return_value=mock_resp) as mk:
            result = sa_es_query(window=120)

        # The ES URL should use the module-level defaults
        req = mk.call_args[0][0]
        url = req.full_url
        assert INDEX in url

        # Verify parsed aggregation data
        aggs = result["aggregations"]
        assert aggs["total"]["value"] == 50
        labels = {b["key"]: b["doc_count"] for b in aggs["labels"]["buckets"]}
        assert labels["NEGATIVE"] == 15
        assert labels["POSITIVE"] == 25

    def test_es_query_window_parameter(self):
        """The window parameter is sent as NUMERIC epoch-millis in the range query.

        Regression guard (2026-09-22): the ES ``timestamp`` field is a long
        epoch-millis (elasticsearch-spark writes TimestampType as millis), so
        date-math strings ("now-300s") 400 against it — the alerting daemon
        then silently saw empty windows and never fired (live-proven: 151
        checks / 0 alerts / no ``sentiment_neg_ratio`` series). Bounds must be
        numbers.
        """
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps({}).encode()

        before = int(time.time() * 1000)
        with patch("src.alerting.sentiment_alert.urlopen", return_value=mock_resp) as mk:
            sa_es_query(window=300)
        after = int(time.time() * 1000)

        req = mk.call_args[0][0]
        body = json.loads(req.data)
        rng = body["query"]["range"]["timestamp"]
        assert isinstance(rng["gte"], int), "gte must be numeric epoch-millis (date-math 400s on long fields)"
        assert isinstance(rng["lte"], int), "lte must be numeric epoch-millis"
        assert abs((rng["lte"] - rng["gte"]) - 300_000) <= 1_000, "window must be 300s in ms"
        assert before <= rng["lte"] <= after + 1_000, "lte must be 'now' at query time"
        assert rng["gte"] >= before - 300_000, "gte must open the 300s window before now"

    def test_es_query_zero_results(self):
        """Query returning empty aggregations is handled gracefully."""
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps({}).encode()

        with patch("src.alerting.sentiment_alert.urlopen", return_value=mock_resp):
            result = sa_es_query(window=120)
        assert "aggregations" not in result or result.get("aggregations", {}).get("total", {}).get("value", 0) == 0


# =============================================================================
# 2. process_alert_check — threshold evaluation
# =============================================================================


class TestProcessAlertCheck:
    @staticmethod
    def _es_response(neg: int, pos: int, neu: int) -> dict:
        """Build an es_query-shaped response."""
        return {
            "aggregations": {
                "total": {"value": neg + pos + neu},
                "labels": {
                    "buckets": [
                        {"key": "NEGATIVE", "doc_count": neg},
                        {"key": "POSITIVE", "doc_count": pos},
                        {"key": "NEUTRAL", "doc_count": neu},
                    ]
                },
            }
        }

    def test_alert_threshold_triggered(self):
        """Alert fires when negative ratio exceeds threshold (30%)."""
        es_data = self._es_response(neg=40, pos=30, neu=30)  # 40% negative
        with patch.object(_as, "es_query", return_value=es_data):
            with patch.object(_as, "send_webhook_alert") as mock_webhook:
                result = _as.process_alert_check(
                    es_url="http://test:9200",
                    index_name="test_idx",
                    threshold=30.0,
                    window_minutes=15,
                    webhook_url="http://hooks.test/alert",
                )
                assert result is not None
                assert result["type"] == "negative_spike"

    def test_alert_threshold_not_triggered(self):
        """No alert when negative ratio is below threshold."""
        es_data = self._es_response(neg=10, pos=60, neu=30)  # 10% negative
        with patch.object(_as, "es_query", return_value=es_data):
            with patch.object(_as, "send_webhook_alert") as mock_webhook:
                result = _as.process_alert_check(
                    es_url="http://test:9200",
                    index_name="test_idx",
                    threshold=30.0,
                    window_minutes=15,
                    webhook_url="http://hooks.test/alert",
                )
                assert result is None

    def test_alert_no_data(self):
        """Empty ES response is handled without error."""
        with patch.object(_as, "es_query", return_value={}):
            # Should not raise
            result = _as.process_alert_check(
                es_url="http://test:9200",
                index_name="test_idx",
                threshold=30.0,
                window_minutes=15,
            )
            assert result is None

    def test_alert_zero_total(self):
        """Total count of 0 is handled gracefully (no threshold eval)."""
        es_data = {"aggregations": {"total": {"value": 0}, "labels": {"buckets": []}}}
        with patch.object(_as, "es_query", return_value=es_data):
            result = _as.process_alert_check(
                es_url="http://test:9200",
                index_name="test_idx",
                threshold=30.0,
                window_minutes=15,
            )
            assert result is None


# =============================================================================
# 3. send_webhook_alert
# =============================================================================


class TestSendWebhookAlert:
    def test_webhook_send(self):
        """Webhook payload is constructed and sent correctly."""
        mock_resp = MagicMock()
        mock_resp.status = 200

        with patch("src.alerting.sentiment_alert.urlopen", return_value=mock_resp) as mk:
            with patch.object(_as, "WEBHOOK_URL", "http://hooks.test/alert"):
                ok = _as.send_webhook_alert(
                    header="ALERT: Negative Sentiment Spike",
                    status_msg="Total: 100 | NEGATIVE: 40 (40.0%)",
                    neg_ratio=40.0,
                    total_count=100,
                )
                assert ok is True

        mk.assert_called_once()
        req = mk.call_args[0][0]
        assert req.full_url == "http://hooks.test/alert"

        payload = json.loads(req.data)
        assert "ALERT: Negative Sentiment Spike" in payload["content"]
        embeds = payload["embeds"]
        assert len(embeds) == 1
        assert embeds[0]["color"] == 15158332  # Red
        fields = {f["name"]: f["value"] for f in embeds[0]["fields"]}
        assert fields["Negative Ratio"] == "40.00%"
        assert fields["Window Volume"] == "100"

    def test_webhook_no_url(self):
        """No webhook URL configured → no request, returns False."""
        with patch.object(_as, "WEBHOOK_URL", ""):
            with patch("src.alerting.sentiment_alert.urlopen") as mk:
                ok = _as.send_webhook_alert(
                    header="ALERT", status_msg="test", neg_ratio=50.0, total_count=10
                )
                assert ok is False
                mk.assert_not_called()

    def test_webhook_send_network_error(self):
        """A network error during webhook send should not raise (logged)."""
        with patch.object(_as, "WEBHOOK_URL", "http://hooks.test/alert"):
            with patch("src.alerting.sentiment_alert.urlopen", side_effect=Exception("Timeout")):
                ok = _as.send_webhook_alert(
                    header="ALERT", status_msg="test", neg_ratio=50.0, total_count=10
                )
                assert ok is False
