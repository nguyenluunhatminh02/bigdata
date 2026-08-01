"""
Tests for alerting modules:

  - src/alerting/sentiment_alert.py   (ES query + alert loop)
  - alerting/alert_service.py         (threshold check + webhook dispatch)

Both modules are tested with fully mocked ES connections (urlopen).

Run:
    pytest tests/test_alerting.py -v --tb=short
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from unittest.mock import MagicMock, patch

import pytest

# ── Path setup ────────────────────────────────────────────────────────────────
_root = os.path.join(os.path.dirname(__file__), "..")
_src = os.path.join(_root, "src")
for _p in [_src, _root]:
    if _p not in sys.path:
        sys.path.insert(0, _p)


# =============================================================================
# Import modules
# =============================================================================

# sentiment_alert.py (under src/) — normal import
from src.alerting.sentiment_alert import es_query as sa_es_query
from src.alerting.sentiment_alert import (
    NEG_THRESHOLD,
    WINDOW_SECONDS,
    ES_URL,
    INDEX,
)

# alert_service.py (at project root) — use importlib to avoid package-name clash
_alert_spec = importlib.util.spec_from_file_location(
    "alert_service",
    os.path.join(_root, "alerting", "alert_service.py"),
)
_as = importlib.util.module_from_spec(_alert_spec)
_alert_spec.loader.exec_module(_as)


# =============================================================================
# 1. sentiment_alert — es_query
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
        """The window parameter is sent in the ES range query."""
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps({}).encode()

        with patch("src.alerting.sentiment_alert.urlopen", return_value=mock_resp) as mk:
            sa_es_query(window=300)

        req = mk.call_args[0][0]
        body = json.loads(req.data)
        gte = body["query"]["range"]["timestamp"]["gte"]
        assert "now-300s" in gte

    def test_es_query_zero_results(self):
        """Query returning empty aggregations is handled gracefully."""
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps({}).encode()

        with patch("src.alerting.sentiment_alert.urlopen", return_value=mock_resp):
            result = sa_es_query(window=60)

        # Should not crash; aggregations may be missing
        assert result == {}


# =============================================================================
# 2. alert_service — process_alert_check
# =============================================================================


class TestAlertServiceCheck:
    def _make_mock_es(self, neg: int, pos: int, neu: int) -> dict:
        """Create a mock ES aggregation response."""
        return {
            "hits": {"total": {"value": neg + pos + neu}},
            "aggregations": {
                "sentiments": {
                    "buckets": [
                        {"key": "NEGATIVE", "doc_count": neg},
                        {"key": "POSITIVE", "doc_count": pos},
                        {"key": "NEUTRAL", "doc_count": neu},
                    ]
                }
            },
        }

    def test_alert_threshold_triggered(self):
        """Alert fires when negative ratio exceeds threshold (30%)."""
        es_data = self._make_mock_es(neg=40, pos=30, neu=30)  # 40% negative
        with patch.object(_as, "query_elasticsearch_sentiment", return_value=es_data):
            with patch.object(_as, "send_webhook_alert") as mock_webhook:
                _as.process_alert_check(
                    es_url="http://test:9200",
                    index_name="test_idx",
                    threshold=30.0,  # 30%
                    window_minutes=15,
                    webhook_url="http://hooks.test/alert",
                )
                mock_webhook.assert_called_once()

    def test_alert_threshold_not_triggered(self):
        """No alert when negative ratio is below threshold."""
        es_data = self._make_mock_es(neg=10, pos=60, neu=30)  # 10% negative
        with patch.object(_as, "query_elasticsearch_sentiment", return_value=es_data):
            with patch.object(_as, "send_webhook_alert") as mock_webhook:
                _as.process_alert_check(
                    es_url="http://test:9200",
                    index_name="test_idx",
                    threshold=30.0,
                    window_minutes=15,
                    webhook_url="http://hooks.test/alert",
                )
                mock_webhook.assert_not_called()

    def test_alert_no_data(self):
        """Empty ES response is handled without error."""
        with patch.object(_as, "query_elasticsearch_sentiment", return_value={}):
            # Should not raise
            _as.process_alert_check(
                es_url="http://test:9200",
                index_name="test_idx",
                threshold=30.0,
                window_minutes=15,
            )

    def test_alert_zero_total(self):
        """Total count of 0 is handled gracefully (no threshold eval)."""
        es_data = {
            "hits": {"total": {"value": 0}},
            "aggregations": {
                "sentiments": {"buckets": []}
            },
        }
        with patch.object(_as, "query_elasticsearch_sentiment", return_value=es_data):
            # Should log "Total posts in window: 0" but not raise
            _as.process_alert_check(
                es_url="http://test:9200",
                index_name="test_idx",
                threshold=30.0,
                window_minutes=15,
            )

    def test_alert_no_webhook_url(self):
        """Alert without webhook URL does not call send_webhook_alert."""
        es_data = self._make_mock_es(neg=50, pos=25, neu=25)  # 50% > 30%
        with patch.object(_as, "query_elasticsearch_sentiment", return_value=es_data):
            with patch.object(_as, "send_webhook_alert") as mock_webhook:
                _as.process_alert_check(
                    es_url="http://test:9200",
                    index_name="test_idx",
                    threshold=30.0,
                    window_minutes=15,
                    # webhook_url omitted
                )
                mock_webhook.assert_not_called()

    def test_alert_fallback_query_on_empty_window(self):
        """When window query returns 0 hits, the fallback (no range) is used."""
        # First call returns 0 hits, second call returns data
        empty_resp = {
            "hits": {"total": {"value": 0}},
            "aggregations": {},
        }
        data_resp = self._make_mock_es(neg=50, pos=25, neu=25)

        mock_resp_empty = MagicMock()
        mock_resp_empty.read.return_value = json.dumps(empty_resp).encode()
        mock_resp_data = MagicMock()
        mock_resp_data.read.return_value = json.dumps(data_resp).encode()

        with patch("urllib.request.urlopen", side_effect=[mock_resp_empty, mock_resp_data]):
            # Should not raise; fallback query was executed
            _as.process_alert_check(
                es_url="http://test:9200",
                index_name="test_idx",
                threshold=30.0,
                window_minutes=15,
            )


# =============================================================================
# 3. alert_service — send_webhook_alert
# =============================================================================


class TestSendWebhookAlert:
    def test_webhook_send(self):
        """Webhook payload is constructed and sent correctly."""
        mock_resp = MagicMock()
        mock_resp.status = 200

        with patch("urllib.request.urlopen", return_value=mock_resp) as mk:
            _as.send_webhook_alert(
                webhook_url="http://hooks.test/alert",
                header="ALERT: Negative Sentiment Spike",
                status_msg="Total: 100 | NEGATIVE: 40 (40.0%)",
                pct_negative=40.0,
                total_count=100,
            )

        mk.assert_called_once()
        req = mk.call_args[0][0]

        # Verify the request target
        assert req.full_url == "http://hooks.test/alert"

        # Verify payload structure
        payload = json.loads(req.data)
        assert payload["username"] == "Kibana Sentiment Alert Bot"
        assert "ALERT: Negative Sentiment Spike" in payload["content"]

        # Verify embed fields
        embeds = payload["embeds"]
        assert len(embeds) == 1
        assert embeds[0]["color"] == 15158332  # Red
        fields = {f["name"]: f["value"] for f in embeds[0]["fields"]}
        assert fields["Negative Ratio"] == "40.00%"
        assert fields["Total Window Volume"] == "100"

    def test_webhook_send_network_error(self):
        """A network error during webhook send should not raise (logged)."""
        with patch("urllib.request.urlopen", side_effect=Exception("Timeout")):
            # Should not raise; error is logged inside send_webhook_alert
            _as.send_webhook_alert(
                webhook_url="http://hooks.test/alert",
                header="ALERT",
                status_msg="test",
                pct_negative=50.0,
                total_count=10,
            )


# =============================================================================
# 4. alert_service — query_elasticsearch_sentiment
# =============================================================================


class TestQueryElasticsearchSentiment:
    def test_query_returns_aggregations(self):
        """ES aggregation response is parsed correctly."""
        es_data = {
            "hits": {"total": {"value": 100}},
            "aggregations": {
                "sentiments": {
                    "buckets": [
                        {"key": "POSITIVE", "doc_count": 60},
                        {"key": "NEGATIVE", "doc_count": 25},
                        {"key": "NEUTRAL", "doc_count": 15},
                    ]
                }
            },
        }
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps(es_data).encode()

        with patch("urllib.request.urlopen", return_value=mock_resp) as mk:
            result = _as.query_elasticsearch_sentiment(
                es_url="http://test:9200",
                index_name="test_idx",
                window_minutes=15,
            )

        # Verify URL construction
        req = mk.call_args[0][0]
        assert "test:9200/test_idx/_search" in req.full_url

        # Verify result parsing
        buckets = result["aggregations"]["sentiments"]["buckets"]
        counts = {b["key"]: b["doc_count"] for b in buckets}
        assert counts["POSITIVE"] == 60
        assert counts["NEGATIVE"] == 25

    def test_query_handles_connection_error(self):
        """Connection error returns empty dict, doesn't crash."""
        with patch("urllib.request.urlopen", side_effect=Exception("Connection refused")):
            result = _as.query_elasticsearch_sentiment(
                es_url="http://test:9200",
                index_name="test_idx",
                window_minutes=15,
            )
        assert result == {}
