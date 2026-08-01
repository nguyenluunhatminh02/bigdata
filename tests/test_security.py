"""
Security-gate tests (Phase 6):
  - dashboard REST 401 without bearer token when DASHBOARD_AUTH=on
  - dashboard WS handshake rejects unauthenticated clients
  - ES basic-auth header built when creds configured
"""

from __future__ import annotations

import json
import os
import sys
from unittest.mock import MagicMock, patch

import pytest

_root = os.path.join(os.path.dirname(__file__), "..")
if _root not in sys.path:
    sys.path.insert(0, _root)

import src.dashboard.realtime_server as rs


# =============================================================================
# Auth gate
# =============================================================================

class TestDashboardAuth:
    @pytest.fixture(autouse=True)
    def _force_auth_on(self):
        """Force auth ON + a known token for these tests."""
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "test-secret-token"):
            yield

    def _run_handler(self, path="/api/stats", headers=None):
        """Run http_handler synchronously (it's async)."""
        import asyncio
        return asyncio.run(rs.http_handler(path, headers or {}))

    def test_rest_rejects_missing_token(self):
        """REST API returns 401 without Authorization header."""
        result = self._run_handler("/api/stats", {})
        assert result is not None
        status, _headers, body = result
        assert status == 401
        assert b"unauthorized" in body

    def test_rest_rejects_wrong_token(self):
        """REST API returns 401 with wrong token."""
        result = self._run_handler("/api/stats", {"Authorization": "Bearer wrong"})
        assert result[0] == 401

    def test_rest_accepts_correct_token(self):
        """REST API proceeds with correct bearer token (reaches ES, not 401)."""
        # Mock ES response so the handler completes without network
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps({"aggregations": {}}).encode()
        with patch.object(rs, "_es_http", None), \
             patch("src.dashboard.realtime_server.urlopen", return_value=mock_resp):
            result = self._run_handler("/api/stats", {"Authorization": "Bearer test-secret-token"})
        assert result is not None
        assert result[0] == 200  # passed auth and completed


class TestDashboardAuthOff:
    def test_open_when_disabled(self):
        """When DASHBOARD_AUTH=off, no token required (local dev default)."""
        assert rs._auth_ok({}) is True
        assert rs._auth_ok({"Authorization": "Bearer anything"}) is True


# =============================================================================
# ES basic auth
# =============================================================================

class TestEsBasicAuth:
    def test_no_creds_no_auth_header(self):
        """With no ES_USERNAME, no Authorization header is sent."""
        with patch.object(rs, "ES_USERNAME", ""), patch.object(rs, "ES_PASSWORD", ""):
            headers = rs._es_headers()
        assert "Authorization" not in headers

    def test_creds_build_basic_header(self):
        """ES_USERNAME/ES_PASSWORD produce a Basic Authorization header."""
        import base64
        with patch.object(rs, "ES_USERNAME", "elastic"), \
             patch.object(rs, "ES_PASSWORD", "s3cr3t"):
            headers = rs._es_headers()
        expected = "Basic " + base64.b64encode(b"elastic:s3cr3t").decode()
        assert headers["Authorization"] == expected
