"""
Security regression tests — Phase 5 fixes.

Covers the Phase-5 security review findings that were actually fixed:
  P0-1  SSRF via dashboard scrape/crawl → CRAWL_ALLOWED_HOSTS allowlist + redirect
        re-validation + literal-IP/private-net rejection (web_scraper)
  P0-2  constant-time token compare + WS upgrade rejected at HTTP layer when
        auth is on (realtime_server)
  P0-3  static-file path traversal -> dist root check (realtime_server)
  P1-5  fail-closed auth (DASHBOARD_AUTH=on + empty token -> deny everything)
  P1-6  /api/comments limit sanitization + WS crawl rate limiter

Run:
    pytest tests/test_security.py -v
"""

from __future__ import annotations

import json
import os
import socket
import sys
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# This module asserts the auth-OFF DEFAULT (test_auth_off_open) and reads
# DASHBOARD_AUTH at import time. Other modules (test_integration_app) set
# DASHBOARD_AUTH=on in the shared process env, which freezes the
# realtime_server global to auth-ON if it imports first. So force the env to
# a KNOWN value at this module's import, and re-import realtime_server under
# it in the fixture (below) so order no longer matters.
os.environ["DASHBOARD_AUTH"] = "off"
os.environ.pop("DASHBOARD_TOKEN", None)


# =============================================================================
# web_scraper SSRF guard
# =============================================================================


@contextmanager
def _policy_env(env: str):
    """Give crawler.web_scraper a CRAWL_ALLOWED_HOSTS value for one test."""
    import crawler.web_scraper as ws

    ws._URL_POLICY_REFRESHED_AT = None
    os.environ["CRAWL_ALLOWED_HOSTS"] = env
    try:
        yield ws
    finally:
        os.environ.pop("CRAWL_ALLOWED_HOSTS", None)
        ws._URL_POLICY_REFRESHED_AT = None


class TestUrlPolicy:
    def test_empty_allowlist_denies_everything(self):
        with _policy_env("") as ws:
            assert not ws._url_allowed("https://example.com")
            assert ws._is_blocked_host("example.com").startswith("host")

    def test_exact_host_allowed(self):
        with _policy_env("example.com") as ws:
            assert ws._url_allowed("https://example.com/article?a=1")
            assert not ws._url_allowed("https://evil.com")

    def test_wildcard_suffix_allowed(self):
        with _policy_env("*.wikipedia.org") as ws:
            assert ws._url_allowed("https://en.wikipedia.org/wiki/X")
            assert not ws._url_allowed("https://wikipedia.org")  # apex not covered

    def test_literal_ip_never_allowed(self):
        with _policy_env("example.com,127.0.0.1,10.0.0.5") as ws:
            assert not ws._url_allowed("http://127.0.0.1/")
            assert not ws._url_allowed("http://10.0.0.5/")

    def test_private_ip_never_allowed_even_when_allowlisted(self):
        # Even listing the IP explicitly must not open private/link-local
        # ranges or cloud metadata.
        with _policy_env("example.com,127.0.0.1,10.1.2.3,169.254.169.254") as ws:
            assert ws._url_allowed("https://example.com/")
            assert not ws._url_allowed("http://127.0.0.1/x")
            assert not ws._url_allowed("http://10.1.2.3/")
            assert not ws._url_allowed("http://169.254.169.254/latest/meta-data/")
            assert not ws._url_allowed("http://192.168.1.1/")

    def test_cloud_metadata_hostname_blocked(self):
        with _policy_env("*") as ws:
            assert ws._is_blocked_host("metadata.google.internal") != ""

    @pytest.mark.parametrize("url", [
        "http://localhost:9200/_cluster/health",
        "http://127.0.0.1/",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
    ])
    def test_internal_targets_always_refused(self, url):
        with _policy_env("*") as ws:
            assert not ws._url_allowed(url), url


# Real-shaped getaddrinfo answers (5-tuples) — public IP only; lets mocked
# fetch tests clear the DNS-rebinding resolution guard without real DNS.
_PUBLIC_ADDRS = [
    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
]


class TestFetchPolicyEnforced:
    def test_fetch_refuses_allowlisted_host_off(self):
        with _policy_env("") as ws:  # empty allowlist
            with pytest.raises(ValueError, match="policy"):
                ws._fetch("https://example.com", timeout=5)

    def test_fetch_refuses_redirect_to_internal(self):
        # External host allowlisted; the response redirects to ES. The
        # fetch must refuse the redirect hop, not follow it.
        with _policy_env("www.publicnews.example") as ws:
            resp = MagicMock()
            resp.is_redirect = True
            resp.headers = {"location": "http://elasticsearch:9200/"}
            resp.raise_for_status = MagicMock()
            client = MagicMock()
            # `with httpx.Client() as c` binds via __enter__ (NOT the mock
            # itself) so configure that callable and its context result.
            client.__enter__.return_value = client
            client.get.return_value = resp
            with patch.object(ws.socket, "getaddrinfo", return_value=_PUBLIC_ADDRS), \
                 patch.object(ws.httpx, "Client", return_value=client):
                with pytest.raises(ValueError, match="redirect target"):
                    ws._fetch("https://www.publicnews.example/a", timeout=5)
            assert client.get.call_count == 1  # only the first hop, never the target

    def test_fetch_allows_public_redirect(self):
        with _policy_env("www.publicnews.example,news.example") as ws:
            first = MagicMock()
            first.is_redirect = True
            first.headers = {"location": "https://news.example/a"}
            first.raise_for_status = MagicMock()
            second = MagicMock()
            second.is_redirect = False
            second.raise_for_status = MagicMock()
            second.encoding = "utf-8"
            second.text = "<html><body>ok</body></html>"
            client = MagicMock()
            client.__enter__.return_value = client
            client.get.side_effect = [first, second]
            with patch.object(ws.socket, "getaddrinfo", return_value=_PUBLIC_ADDRS), \
                 patch.object(ws.httpx, "Client", return_value=client):
                out = ws._fetch("https://www.publicnews.example/a", timeout=5)
            assert out == second.text  # followed the public→public redirect
            assert client.get.call_count == 2

    def test_dns_rebinding_refused_at_resolution(self):
        # The allowlisted hostname's DNS NOW answers with a private address
        # (the classic rebinding attacker move). The fetch must refuse at
        # resolution, before any connection is attempted.
        with _policy_env("www.publicnews.example") as ws:
            with patch.object(ws.socket, "getaddrinfo", return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 6, "",
                 ("93.184.216.34", 0)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "",
                 ("10.0.0.9", 0)),
            ]):
                with pytest.raises(ValueError, match="10.0.0.9"):
                    ws._fetch("https://www.publicnews.example/a", timeout=5)

    def test_dns_resolve_failure_is_fail_closed(self):
        # NXDOMAIN / blocked resolver → deny, never try to connect anyway.
        with _policy_env("www.publicnews.example") as ws:
            def boom(host, *_a, **_k):
                raise socket.gaierror("Name or service not known")
            with patch.object(ws.socket, "getaddrinfo", side_effect=boom):
                with pytest.raises(ValueError, match="fail-closed"):
                    ws._fetch("https://www.publicnews.example/a", timeout=5)


class TestScrapeUrlDirect:
    def test_scrape_url_refused_when_allowlist_off(self):
        import crawler.web_scraper as ws

        ws._URL_POLICY_REFRESHED_AT = None
        with patch.dict(os.environ, {"CRAWL_ALLOWED_HOSTS": ""}, clear=False):
            assert ws.scrape_url("https://example.com") is None


# =============================================================================
# realtime_server auth + traversal + limits
# =============================================================================


@pytest.fixture(autouse=True)
def _ws_mod_stub():
    """Stub the websockets package before importing realtime_server."""
    import types

    ws_mod = types.ModuleType("websockets")
    ws_srv = types.ModuleType("websockets.server")
    ws_srv.serve = MagicMock()
    ws_mod.server = ws_srv
    for name, mod in [("websockets", ws_mod), ("websockets.server", ws_srv)]:
        if name not in sys.modules:
            sys.modules[name] = mod
    yield


@pytest.fixture
def rs(_ws_mod_stub):
    # Re-import fresh under THIS module's pinned env (auth off), evicting any
    # module a prior test file imported with different env (integration's
    # live servers run auth-on). Must return the NEW module — a stale handle
    # from before the eviction would keep the OLD auth-on global.
    for key in ("dashboard.realtime_server", "src.dashboard.realtime_server"):
        sys.modules.pop(key, None)
    # STATEMENT form, NOT `from dashboard import realtime_server`: the `from`
    # form short-circuits through the parent's existing `realtime_server`
    # attribute (hasattr check) and re-caches the STALE auth-on module. The
    # statement form calls _find_and_load, which re-executes the file under
    # the pinned env above. (Verified empirically — the `from` form kept the
    # stale module and the auth-off tests failed.)
    import dashboard.realtime_server as m  # noqa: E402 - fixture-local import

    return m


class TestAuthGate:
    def test_auth_off_open(self, rs):
        assert rs._auth_ok({"Authorization": "anything"})

    def test_auth_on_accepts_token(self, rs):
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "s3cret"):
            assert rs._auth_ok({"Authorization": "Bearer s3cret"})
            assert not rs._auth_ok({"Authorization": "Bearer wrong"})
            assert not rs._auth_ok({})

    def test_auth_on_empty_token_denies_all(self, rs):
        # Fail closed
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", ""):
            assert not rs._auth_ok({"Authorization": "Bearer "})
            assert not rs._auth_ok({"Authorization": "Bearer whatever"})

    def test_health_bypasses_auth_gate(self, rs):
        # /api/health sits BEFORE the auth gate (container healthchecks have
        # no bearer). Regression: Phase 28 moved it out from behind the gate
        # after dashboard+caddy showed "unhealthy" (auth-on returned 401).
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"), \
             patch.object(rs, "urlopen", return_value=MagicMock()):
            status, _h, _b = _run_handler(rs, "/api/health", {})
            assert status == 200

    def test_stats_requires_auth_when_on(self, rs):
        # The gate still protects everything else — /api/stats must 401
        # without a bearer.
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"):
            status, _h, body = _run_handler(rs, "/api/stats?range=1h", {})
            assert status == 401
            assert json.loads(body)["error"] == "unauthorized"

    def test_upgrade_rejected_at_http_layer_when_auth_on(self, rs):
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"):
            status, headers, body = _run_handler(rs, "/", {"Upgrade": "websocket"})
            assert status == 401
            assert json.loads(body)["error"] == "unauthorized"

    def test_upgrade_passes_through_when_auth_off(self, rs):
        with patch.object(rs, "DASHBOARD_AUTH", False):
            assert _run_handler(rs, "/", {"Upgrade": "websocket"}) is None

    def test_upgrade_allowed_with_token_when_auth_on(self, rs):
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "rng1"):
            headers = {"Upgrade": "websocket",
                       "Authorization": "Bearer tok",
                       "Sec-WebSocket-Protocol": "dashboard-auth.tok"}
            assert _run_handler(rs, "/", headers) is None

    def test_upgrade_rejects_header_without_subprotocol(self, rs):
        # Strict contract: EVERY credentialed connection negotiates the
        # subprotocol. A valid bearer WITHOUT the offer is refused — the
        # echo would otherwise be missing (client SPA forbids protocol=''),
        # leaving a half-trusted socket.
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "rng1"):
            headers = {"Upgrade": "websocket", "Authorization": "Bearer tok"}
            status, _h, body = _run_handler(rs, "/", headers)
            assert status == 401
            assert json.loads(body)["error"] == "unauthorized"

    def test_upgrade_rejects_bootstrap_without_subprotocol(self, rs):
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "rng1"):
            headers = {"Upgrade": "websocket",
                       "Authorization": "Bearer rng1"}  # valid header, no offer
            status, _h, _b = _run_handler(rs, "/", headers)
            assert status == 401

    def test_upgrade_allowed_with_bootstrap_subprotocol(self, rs):
        # The SPA cannot set ws:// headers; it authenticates by offering
        # "dashboard-auth.<bootstrap>" as Sec-WebSocket-Protocol (RFC 6455
        # subprotocol). The HTTP-layer gate must accept it like a Bearer.
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "rng1"):
            headers = {"Upgrade": "websocket",
                       "Sec-WebSocket-Protocol": "dashboard-auth.rng1"}
            assert _run_handler(rs, "/", headers) is None

    def test_upgrade_rejected_with_wrong_subprotocol(self, rs):
        # Wrong candidate: must be rejected at HTTP layer (constant 401),
        # not accepted and closed later — the close-frame timing oracle.
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "rng1"):
            for offered in ("dashboard-auth.rng2",
                            "chat", "dashboard-auth.",
                            "", "dashboard-auth.dashboard-auth.rng1"):
                headers = {"Upgrade": "websocket",
                           "Sec-WebSocket-Protocol": offered}
                status, _h, body = _run_handler(rs, "/", headers)
                assert status == 401, repr(offered)
                assert json.loads(body)["error"] == "unauthorized"

    def test_upgrade_fail_closed_when_token_unset(self, rs):
        # auth=on + token unset: /api/token never issues a bootstrap, so even
        # a valid-looking subprotocol offer can't reopen the gate.
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", ""), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "rng1"):
            headers = {"Upgrade": "websocket",
                       "Sec-WebSocket-Protocol": "dashboard-auth.rng1"}
            status, _h, _b = _run_handler(rs, "/", headers)
            assert status == 401

    def test_subprotocol_echo_callback_negotiates_only_valid_offers(self, rs):
        # select_subprotocol is what websockets calls to pick the echo.
        # It must return None for everything bogus (handshake continues
        # WITHOUT a subprotocol → SPA rejects the connection clientside)
        # and only echo genuine dashboard-auth.<token> offers.
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "tok"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "rng1"):
            assert rs._select_ws_subprotocol(["chat", "other"]) is None
            assert rs._select_ws_subprotocol(
                ["chat", "dashboard-auth.wrong"]) is None
            assert rs._select_ws_subprotocol(
                ["chat", "dashboard-auth.rng1"]) == "dashboard-auth.rng1"
            assert rs._select_ws_subprotocol(
                ["dashboard-auth.tok"]) == "dashboard-auth.tok"  # real token
            # Empty offers / empty secret: never accept.
            assert rs._select_ws_subprotocol(["dashboard-auth."]) is None
            assert rs._select_ws_subprotocol([]) is None

    def test_subprotocol_auth_off_passes_through(self, rs):
        # Auth off: subprotocol gate is open (mirrors test_auth_off_open).
        with patch.object(rs, "DASHBOARD_AUTH", False):
            headers = {"Upgrade": "websocket",
                       "Sec-WebSocket-Protocol": "dashboard-auth.rng1"}
            assert _run_handler(rs, "/", headers) is None

    def test_ws_handshake_auth_reads_headers_case_insensitively(self, rs):
        # ws_handler() reads live ws.request_headers — a websockets `Headers`
        # object whose keys are LOWER-CASED (`dict(headers)` yields
        # 'authorization', not 'Authorization'). Regression for the Phase-4
        # live-socket finding: the WS handshake denied every valid token
        # because ws_handler round-tripped through dict() and _auth_ok's
        # case-sensitive .get("Authorization") then missed. (REST stayed
        # intact — http_handler passes the Headers object straight to
        # _auth_ok, whose .get IS case-insensitive.)
        class LowerCasedHeaders(dict):
            """Minimal stand-in for websockets.datastructures.Headers:
            keys stored lower-cased; .get() is case-insensitive like the
            real type (test_security stubs out the websockets package, so
            the real type is not importable here)."""

            def __init__(self, *args, **kwargs):
                super().__init__()
                for k, v in dict(*args, **kwargs).items():
                    super().__setitem__(str(k).lower(), v)

            def update(self, *args, **kwargs):
                for k, v in dict(*args, **kwargs).items():
                    self[str(k).lower()] = v

            def __setitem__(self, key, value):
                super().__setitem__(str(key).lower(), value)

            def get(self, key, default=None):
                return super().get(str(key).lower(), default)

        live = LowerCasedHeaders({
            "Authorization": "Bearer s3cret", "Upgrade": "websocket"})
        # dict(Headers) keeps the lower-cased keys — exactly the shape the
        # old ws_handler's dict-conversion produced.
        converted = dict(live)
        assert "Authorization" not in converted
        assert converted.get("authorization") == "Bearer s3cret"

        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "s3cret"):
            # The Headers object itself (REST path) must authenticate ...
            assert rs._auth_ok(live) is True
            # ... and so must the dict-converted form the old code relied on:
            # the fix must normalize before lookup OR keep the object.
            assert rs._auth_ok(converted) is True


class TestPathTraversal:
    def _traversal_request(self, dist, target):
        """Request string whose path components land on *target* when
        resolved against dist (target may be outside dist)."""
        rel = os.path.relpath(target, dist)  # may contain '../..'
        return "/" + rel

    def test_traversal_never_serves_file_outside_dist(self, rs):
        dist = rs.FRONTEND_DIST.resolve()
        # repo root = 4 levels above dist: repo/src/dashboard/frontend/dist
        repo_root = dist
        for _ in range(4):
            repo_root = repo_root.parent
        target = (repo_root / "README.md").resolve()
        assert target.exists(), "test setup: README.md must exist"

        # The request whose components resolve out of dist:
        request = self._traversal_request(dist, target)
        assert "../" in request
        status, headers, body = _run_handler(rs, request, {})
        assert status == 200
        assert dict(headers).get("Content-Type") == "text/html"
        assert b"# Big Data Sentiment" not in body  # never the README content

    def test_dotdot_into_parent_dirs_falls_back_to_index(self, rs):
        # Request that resolves into src/ (outside dist) → SPA fallback,
        # not a leaked file.
        dist = rs.FRONTEND_DIST.resolve()
        target = (dist.parent.parent / "realtime_server.py").resolve()
        assert target.exists(), "test setup: realtime_server.py must exist"
        request = self._traversal_request(dist, target)
        status, headers, body = _run_handler(rs, request, {})
        assert status == 200
        assert dict(headers).get("Content-Type") == "text/html"
        assert b"def http_handler" not in body

    def test_normal_asset_still_served(self, rs):
        # A benign request inside dist keeps working.
        dist = rs.FRONTEND_DIST.resolve()
        index = dist / "index.html"
        if not index.exists():
            pytest.skip("no built frontend in this checkout")
        status, headers, body = _run_handler(rs, "/index.html", {})
        assert status == 200
        assert dict(headers).get("Content-Type") == "text/html"
        assert len(body) > 100


class TestBootstrapRotation:
    """Verify /api/token rotates the bootstrap when the real token is
    presented, and the PREVIOUS bootstrap stops working immediately."""

    def test_bootstrap_rotates_on_real_token(self, rs):
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "real"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "old_rng"):
            # Normal /api/token → still the current bootstrap
            _, _, body = _run_handler(rs, "/api/token", {})
            assert json.loads(body)["data"]["token"] == "old_rng"
            # Real-token refresh → bootstrap rotates
            _, _, body = _run_handler(rs, "/api/token?token=real", {})
            new = json.loads(body)["data"]["token"]
            assert new != "old_rng"
            # Second fetch returns the NEW bootstrap
            _, _, body = _run_handler(rs, "/api/token", {})
            assert json.loads(body)["data"]["token"] == new

    def test_old_bootstrap_fails_after_rotation(self, rs):
        """The stolen pre-restart bootstrap must not survive rotation."""
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "real"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "old_rng"):
            # Simulate the real-token refresh
            _run_handler(rs, "/api/token?token=real", {})
            # ws_handler reads the module global; the old value must be gone
            assert rs._AUTH_BOOTSTRAP_TOKEN != "old_rng"

    def test_wrong_real_token_does_not_rotate(self, rs):
        with patch.object(rs, "DASHBOARD_AUTH", True), \
             patch.object(rs, "DASHBOARD_TOKEN", "real"), \
             patch.object(rs, "_AUTH_BOOTSTRAP_TOKEN", "old_rng"):
            _, _, body = _run_handler(rs, "/api/token?token=wrong", {})
            assert json.loads(body)["data"]["token"] == "old_rng"  # unchanged


class TestCommentsLimit:
    def test_limit_non_integer_400(self, rs):
        with patch.object(rs, "es_post", return_value={"hits": {"hits": []}}):
            status, _h, body = _run_handler(rs, "/api/comments?limit=abc", {})
        assert status == 400

    def test_limit_too_large_400(self, rs):
        with patch.object(rs, "es_post", return_value={"hits": {"hits": []}}):
            status, _h, body = _run_handler(rs, "/api/comments?limit=99999999", {})
        assert status == 400

    def test_limit_zero_400(self, rs):
        with patch.object(rs, "es_post", return_value={"hits": {"hits": []}}):
            status, _h, body = _run_handler(rs, "/api/comments?limit=0", {})
        assert status == 400

    def test_limit_valid_passes_through(self, rs):
        with patch.object(rs, "es_post", return_value={"hits": {"hits": []}}):
            status, _h, body = _run_handler(rs, "/api/comments?limit=50", {})
        assert status == 200
        assert json.loads(body)["data"] == []


class MockWs:
    def __init__(self):
        self.sent = []

    async def send(self, payload):
        self.sent.append(payload)


def _run_handler(rs, path, headers):
    """Run rs.http_handler synchronously in a throwaway loop."""
    import asyncio

    async def run():
        return await rs.http_handler(path, headers)

    return asyncio.run(run())


class TestCrawlRateLimit:
    def test_budget_exhausted_gets_429_text(self, rs):
        import time

        class FakeWs:
            def __init__(self):
                self.sent = []
                self.request_headers = {}

            async def send(self, p):
                self.sent.append(p)

        ws = FakeWs()
        now = time.time()
        stamps = [now - 1.0] * 5  # five commands inside the window
        ws._crawl_stamps = __import__("collections").deque(stamps)
        assert rs._crawl_limited(ws) is True
        # The heartbeat is separate; _crawl_limited speaks for crawl only.
        assert len(ws.sent) == 0

    def test_budget_refills_after_window(self, rs):
        import collections
        import time

        ws = MockWs()
        old = time.time() - 20.0  # outside the 10s window
        ws._crawl_stamps = collections.deque([old - i for i in range(5)])
        assert rs._crawl_limited(ws) is False  # window slid away

    def test_crawl_slot_caps_concurrency(self, rs):
        rs._crawl_slots[0] = 0.0
        assert rs._try_crawl_slot() is True
        assert rs._try_crawl_slot() is False  # second concurrent crawl refused
        rs._crawl_slots[0] = 0.0  # reset for other tests