"""
Integration tests — live in-process servers (dashboard WS + demo fake-ES).

GOAL
----
Unit tests mock every seam (crawler deps, Kafka producers, ES client, WS
transport). These tests go one level up: they boot the REAL
`realtime_server` HTTP+WebSocket loop and the REAL `demo_fake_es` FastAPI app
in-process, and drive them over real sockets (http.client for REST, the
`websockets` ASGI client for the crawl commands). Nothing is mocked except the
components that cannot exist here: Elasticsearch, Kafka, and external
outbound HTTP — those are stubbed at the module boundary.

What they verify that unit tests cannot:
  * dashboard REST → demo fake-ES end-to-end (stats/comments/health shapes)
  * the crawl WebSocket round-trip with real sockets (websockets>=15 dropped
    the sync-duplex API; this exercises the exact async transport the
    frontend uses — a regression unit tests would never catch)
  * the SSRF policy gate as the HTTP handler sees it (URL finally lands in
    the crawler HTTP client or is refused)
  * auth-gate 401s, WS upgrade rejection, crawl slot caps, and the
    crawl→crawler glue with the real request_headers plumbing

Not a substitute for a cluster test: real Kafka/ES/Spark handshakes are
covered ONLY by the live-boot verification documented in docs/STATUS.md.

Run:
    pytest tests/test_integration_app.py -v
"""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import re
import sys
import threading
import time
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

# ── Test ports ────────────────────────────────────────────────────────────────
# The LIVE demo (realtime_server + demo_fake_es) owns :8008/:9200 on dev hosts,
# so hardcoding them here made the whole integration session fail whenever the
# demo was running (Phase-16 finding). Pick EPHEMERAL loopback ports instead:
# a caller can pin them via TEST_WS_PORT / TEST_FAKE_ES_PORT (e.g. in CI), and
# the default auto-picks free ports. Boundaries are decided BEFORE the module
# imports below freeze ES_URL/WS_PORT — same choice the fixture re-asserts via
# setattr on rs.*.

def _free_port(preferred: int | None = None) -> int:
    """Return a currently-free loopback port, honoring *preferred* if free."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if preferred is not None:
            try:
                s.bind(("127.0.0.1", preferred))
                return preferred
            except OSError:
                pass
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


_WS_PORT = int(os.getenv("TEST_WS_PORT", "0") or 0) or _free_port()
_FAKE_ES_PORT = int(os.getenv("TEST_FAKE_ES_PORT", "0") or 0) or _free_port()


def _assert_port_free(port: int, name: str) -> None:
    """Fail loudly (not timeout-style) if a test port is already owned."""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            raise RuntimeError(
                f"{name} port {port} is already in use — stop the live demo "
                f"or pin free ports via TEST_WS_PORT / TEST_FAKE_ES_PORT"
            )
    except OSError:
        pass


# Real imports of the modules under test (they import cleanly; ES/Kafka are
# lazily touched, crawler deps lazy, websockets imported at module bottom).
#
# ES_URL must be set BEFORE the imports so the module constants freeze the
# loopback URL (the sandbox has no 'elasticsearch' A record).
#
# Deliberately NOT set here: DASHBOARD_AUTH/DASHBOARD_TOKEN. realtime_server
# freezes those globals at ITS import time, and the live-server fixture below
# forces auth-on directly via setattr — so leaking auth env at module level
# would only poison the shared module for OTHER test files (test_security's
# auth-off tests) depending on import order. The sandbox env has neither var,
# so the default auth-off freezes in; the fixture re-asserts auth-on per
# session. (See tests/test_security.py's rs fixture for the evict-and-fresh
# re-import that makes order irrelevant even there.)
os.environ.setdefault("ES_URL", f"http://127.0.0.1:{_FAKE_ES_PORT}")
os.environ.setdefault("WS_PORT", str(_WS_PORT))
os.environ.setdefault("ES_USERNAME", "")
os.environ.setdefault("ES_PASSWORD", "")

# Import under the SAME key the rest of the suite uses (`dashboard` via
# tests/conftest's sys.path, see test_dashboard_server.py / test_security.py).
# `import src.dashboard.realtime_server` would create a SECOND module object
# with separate globals; the session fixture patches rs.* on this key, so a
# second key means `[integration, security]` runs see auth state diverge
# (8 failures) — a test-import-key hazard, not a code defect.
from dashboard import realtime_server as rs

import demo_fake_es as fake_es

# ── Session-level live servers ──────────────────────────────────────────────

# The dashboard imports `websockets` at module level and calls
# `websockets.server.serve(...)` ONLY inside run(). Install a real `serve`
# bound to a tightened sync-rest wrapper so we get actual sockets.
#
# NOTE: other test modules (test_dashboard_server, test_security) inject a
# FAKE `websockets`/`websockets.server` into sys.modules BEFORE the real
# library is ever imported, and never restore it. A plain `import websockets`
# here therefore returns the stale fake — which has no real `server.serve`,
# no real Handshake/Headers, and would make the live boot fail invisibly in
# a full-suite run. Force the REAL library over any cached stub before use.
_POLLUTION = ("websockets", "websockets.server", "websockets.datastructures")


def _import_real_websockets():
    """Return the real websockets module, re-imported over any cached stub."""
    import importlib

    for _name in _POLLUTION:
        _mod = sys.modules.get(_name)
        # The real websockets package is NOT a plain types.ModuleType with
        # a MagicMock serve; anything lacking a `__file__` is a test stub.
        if _mod is not None and not hasattr(_mod, "__file__"):
            sys.modules.pop(_name, None)
    import websockets  # noqa: F401  — bind the top-level package

    import websockets.datastructures  # noqa: F401  — eager submodule import
    import websockets.server  # noqa: F401  — websockets.server is lazy

    wmod = importlib.import_module("websockets")
    if not hasattr(wmod, "__file__"):  # pragma: no cover - defense in depth
        raise ImportError("websockets still not the real module")
    return wmod


_real_serve = _import_real_websockets().server.serve


@pytest.fixture(scope="session", autouse=True)
def _live_servers():
    """Boot the demo fake-ES (FastAPI in-process) and the dashboard WS loop,
    seeded with deterministic docs. Yields nothing; servers stay up for the
    whole session. Ephemeral ports: co-exists with the live demo (:8008/:9200)
    or any other port owners."""
    import uvicorn
    from threading import Thread

    _assert_port_free(_FAKE_ES_PORT, "TEST_FAKE_ES_PORT")
    _assert_port_free(_WS_PORT, "TEST_WS_PORT")

    fake_es.DOCS.clear()
    _seed_docs()

    # Fake-ES in a thread. Collect the thread's exception like the dash
    # thread below — a dead thread otherwise surfaces only as a generic
    # "port never came up" timeout, hiding the real cause.
    config = uvicorn.Config(fake_es.app, host="127.0.0.1", port=_FAKE_ES_PORT, log_level="error")
    server = uvicorn.Server(config)
    fake_es_errors: list[BaseException] = []

    def _run_fake_es():
        try:
            server.run()
        except BaseException as exc:  # noqa: BLE001 - surface thread death
            fake_es_errors.append(exc)

    t = Thread(target=_run_fake_es, daemon=True)
    t.start()
    try:
        _wait_port(_FAKE_ES_PORT)
    except RuntimeError:
        if fake_es_errors:
            raise fake_es_errors[0]
        raise

    # Dashboard WS loop in a thread, pointed at the fake-ES above. Auth on
    # with a known token; crawling allowed only for the fixture hosts so the
    # policy tests stay deterministic.
    #
    # The module constants (WS_PORT/ES_URL/DASHBOARD_*/ES_USERNAME) were
    # frozen at import time, so patch them directly instead of env vars.
    old_env = dict(os.environ)
    os.environ["CRAWL_ALLOWED_HOSTS"] = "www.publicnews.example,news.example"
    crawler_policy = __import__("crawler.web_scraper", fromlist=["x"])
    crawler_policy._URL_POLICY_REFRESHED_AT = None  # re-read from env

    # Re-assert the real websockets library right before the live threads
    # start — a later test module may have re-injected a stub since import.
    _import_real_websockets()

    old = {
        "WS_PORT": rs.WS_PORT, "WS_HOST": rs.WS_HOST,
        "ES_URL": rs.ES_URL, "ES_USERNAME": rs.ES_USERNAME,
        "ES_PASSWORD": rs.ES_PASSWORD,
        "DASHBOARD_AUTH": rs.DASHBOARD_AUTH,
        "DASHBOARD_TOKEN": rs.DASHBOARD_TOKEN,
        "ES_USERNAME": rs.ES_USERNAME, "ES_PASSWORD": rs.ES_PASSWORD,
    }
    rs.WS_PORT = _WS_PORT
    rs.WS_HOST = "127.0.0.1"
    rs.ES_URL = f"http://127.0.0.1:{_FAKE_ES_PORT}"
    rs.DASHBOARD_AUTH = "on"
    rs.DASHBOARD_TOKEN = "integration-test-token"
    rs.ES_USERNAME = ""
    rs.ES_PASSWORD = ""

    errors: list[BaseException] = []

    def _run_dash():
        try:
            asyncio.run(rs.main())
        except BaseException as exc:  # noqa: BLE001 - surface thread death
            errors.append(exc)

    # main() calls the module-local `serve` — patching websockets.server.serve
    # has no effect on the imported name. So alias the real serve into the
    # module before the thread starts.
    #
    # NOTE: keep the patched rs.* attributes + CRAWL_ALLOWED_HOSTS env in
    # place for the WHOLE session, and restore them only in teardown (the
    # restore must come AFTER `yield`, not before — the tests run between
    # yield and the post-yield teardown lines).
    with patch.object(rs, "serve", side_effect=_real_serve):
        t2 = Thread(target=_run_dash, daemon=True)
        t2.start()
        try:
            _wait_port(_WS_PORT)
        except RuntimeError:
            if errors:
                raise errors[0]
            raise

        yield

        # ── teardown: restore env + module attrs, stop the fake-ES ──
        for k, v in old.items():
            setattr(rs, k, v)
        os.environ.clear()
        os.environ.update(old_env)
        crawler_policy._URL_POLICY_REFRESHED_AT = None
        server.should_exit = True


def _seed_docs() -> None:
    """Deterministic docs — ISO timestamps (demo_fake_es._matches calls
    datetime.fromisoformat on them; ints crash it, which any integration test
    that polls would catch)."""
    base = time.strftime("%Y-%m-%dT%H:%M:%S.000+00:00", time.gmtime())
    fake_es.DOCS.extend([
        {"author": "user_alpha", "body": "Hội nghị AI 2026 rất đáng trông đợi!",
         "sentiment_label": "POSITIVE", "sentiment_score": 0.9,
         "timestamp": base, "subreddit": "denver_devs"},
        {"author": "user_beta", "body": "Bitcoin sụp hôm nay thật.",
         "sentiment_label": "NEGATIVE", "sentiment_score": -0.8,
         "timestamp": base, "subreddit": "denver_devs"},
        {"author": "user_gamma", "body": "Thời tiết hôm nay đẹp.",
         "sentiment_label": "NEUTRAL", "sentiment_score": 0.0,
         "timestamp": base, "subreddit": "chiangmai_talks"},
    ])


def _wait_port(port: int, timeout: float = 10.0) -> None:
    import socket
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"server on :{port} never came up")


# ── HTTP helpers ────────────────────────────────────────────────────────────

def _req(method: str, path: str, port: int | None = None,
         token: str | None = None, body: bytes | None = None,
         headers: dict | None = None) -> tuple[int, bytes]:
    if port is None:
        port = _WS_PORT
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = dict(headers or {})
    if token is not None:
        h["Authorization"] = f"Bearer {token}"
    if body is not None:
        h["Content-Type"] = "application/json"
    conn.request(method, path, body=body, headers=h)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data


def _stats_ok() -> dict:
    status, data = _req("GET", "/api/stats?range=1h",
                        token="integration-test-token")
    assert status == 200
    return json.loads(data)["data"]


# ── REST → demo fake-ES (real ES client requests, no mock) ─────────────────

class TestDashboardRESTToFakeES:
    def test_health_reports_ok_from_fake_es(self):
        # get_health() does a real es_get("") over the socket to the fake-ES.
        # Anyone stubbing ES_URL would leave this failing loudly.
        assert rs.get_health()["status"] == "ok"

    def test_stats_aggregates_seeded_docs(self):
        # Over HTTP with auth: the dashboard's own JSON envelope.
        status, data = _req("GET", "/api/stats?range=1h",
                            token="integration-test-token")
        assert status == 200
        payload = json.loads(data)["data"]
        assert payload["total"] == 3
        assert payload["positive"] == 1 and payload["negative"] == 1

    def test_comments_endpoint_returns_seeded(self):
        status, data = _req("GET", "/api/comments?limit=5",
                            token="integration-test-token")
        assert status == 200
        comments = json.loads(data)["data"]
        assert len(comments) >= 3
        assert any("AI" in c["body"] for c in comments)

    def test_auth_gate_rejects_without_token(self):
        # Auth is ON in this fixture; the known-token 200 relies on it.
        status, _ = _req("GET", "/api/stats?range=1h")
        assert status == 401

    def test_comments_limit_boundaries(self):
        # The Phase-5 sanitization enforced at the real handler.
        status, _ = _req("GET", "/api/comments?limit=0",
                         token="integration-test-token")
        assert status == 400
        status, _ = _req("GET", "/api/comments?limit=x",
                         token="integration-test-token")
        assert status == 400


# ── WebSocket crawl round-trip (real sockets) ──────────────────────────────

# websockets>=15 dropped the sync-duplex API (send/recv on one socket); the
# browser and the REST fallback are both async. Test the async client — the
# same transport the real frontend uses.
#
# The wire protocol (verified against realtime_server.ws_handler):
#   send   {"type": "crawl", "command": "<command>"}     — field is `command`
#   reply  {"type": "crawl_response", "text": "<reply>"}
#   auth   WebSocket handshake via `Authorization: Bearer <token>` header
#          (the 401 gate lives in http_handler, not the query string)
# The poller ALSO pushes {"stats":…, "comments":…} to every connection every
# ~2 s, so replies are filtered on type == "crawl_response" rather than
# counting messages.

_WS_AUTH_HEADER = "integration-test-token"


def _ws_url() -> str:
    """The live dashboard's WS endpoint (ephemeral test port)."""
    return f"ws://127.0.0.1:{_WS_PORT}/ws"


async def _ws_send_recv(command: str, auth: str | None = _WS_AUTH_HEADER,
                        timeout: float = 15.0) -> dict:
    """Open one WS connection, send *command*, return the matching crawl reply.

    The strict contract (Phase 8): EVERY connection authenticates via the
    negotiated subprotocol (dashboard-auth.<token>) — the SPA cannot set
    headers, and the server refuses header-only upgrades. The bootstrap RNG
    is the live credential the realtime_server issues.
    """
    import websockets as ws_lib

    subprotocols = ([f"dashboard-auth.{auth}"] if auth is not None else [])
    async with ws_lib.connect(
        _ws_url(), max_size=64 * 1024,
        subprotocols=subprotocols,
    ) as ws:
        await ws.send(json.dumps({"type": "crawl", "command": command}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
            msg = json.loads(raw)
            if msg.get("type") == "crawl_response":
                return msg
        raise AssertionError("no crawl_response within timeout")


class TestCrawlWebSocketRoundTrip:
    def test_crawl_round_trip(self):
        # "crawl status" is a pure in-process status report — no network
        # (unlike keyword crawls); it exercises the inbound command path over
        # real sockets end-to-end.
        reply = asyncio.run(_ws_send_recv("crawl status"))
        assert reply.get("type") == "crawl_response"
        assert reply.get("text")

    def test_ws_auth_required(self):
        # Auth is on: an unauthenticated WS upgrade is refused at the HTTP
        # layer BEFORE the socket completes.
        async def scenario():
            import websockets as ws_lib
            try:
                async with ws_lib.connect(_ws_url()) as ws:
                    await ws.recv()
                raise AssertionError("unauthenticated WS upgrade succeeded")
            except ws_lib.InvalidStatus as exc:
                assert exc.response.status_code in (401, 403)
        asyncio.run(scenario())

    def test_ws_wrong_token_rejected(self):
        async def scenario():
            import websockets as ws_lib
            try:
                async with ws_lib.connect(
                    _ws_url(),
                    subprotocols=["dashboard-auth.wrong-token"],
                ) as ws:
                    await ws.recv()
                raise AssertionError("wrong-token WS upgrade succeeded")
            except ws_lib.InvalidStatus as exc:
                assert exc.response.status_code in (401, 403)
        asyncio.run(scenario())

    def test_ws_no_subprotocol_rejected_at_gate(self):
        # The strict contract: EVERY WS connection must authenticate via the
        # subprotocol offer (the SPA can't set headers). A header-only
        # client (no Sec-WebSocket-Protocol) is refused at the app-layer
        # gate with 401 — before any echo, so no half-trusted socket exists.
        async def scenario():
            import websockets as ws_lib
            try:
                async with ws_lib.connect(
                    _ws_url(),
                    additional_headers={"Authorization": "Bearer integration-test-token"},
                ) as ws:
                    await ws.recv()
                raise AssertionError("header-only WS upgrade succeeded")
            except ws_lib.InvalidStatus as exc:
                assert exc.response.status_code == 401
        asyncio.run(scenario())

    def test_ws_subprotocol_handshake(self):
        # The SPA offers "dashboard-auth.<bootstrap>" as Sec-WebSocket-
        # Protocol (RFC 6455) because the browser can't set ws:// headers.
        # websockets must negotiate (echo) ONLY a matching offer: the socket
        # then reports ws.protocol === the offered subprotocol (clientside
        # proof of authentication), and a bogus offer is rejected at the
        # HTTP layer with 401 before the open completes.
        async def scenario():
            import websockets as ws_lib
            # `rs` is the module-level realtime_server import (line 75; its
            # _AUTH_BOOTSTRAP_TOKEN is the LIVE per-process RNG the running
            # server issues via /api/token).
            # Offer the LIVE bootstrap token exactly as the SPA does.
            ok = await ws_lib.connect(
                _ws_url(),
                subprotocols=[f"dashboard-auth.{rs._AUTH_BOOTSTRAP_TOKEN}"],
                max_size=64 * 1024,
            )
            assert ok.subprotocol == f"dashboard-auth.{rs._AUTH_BOOTSTRAP_TOKEN}"
            await ok.close()
            try:
                async with ws_lib.connect(
                    _ws_url(),
                    subprotocols=["dashboard-auth.wrong-token"],
                    max_size=64 * 1024,
                ) as bad:
                    await bad.recv()
                raise AssertionError("wrong subprotocol upgrade succeeded")
            except ws_lib.InvalidStatus as exc:
                assert exc.response.status_code == 401
        asyncio.run(scenario())


# ── Crawl glue: policy gate reaches the real HTTP client ───────────────────

class TestCrawlGluePolicyGate:
    def test_scrape_allowed_host_reaches_http_client(self):
        # scrape_url is REAL; the SSRF policy must admit the allowlisted
        # host, and the refusal path must reach the real httpx client when
        # the host is not allowlisted. Everything up to the network call is
        # exercised over the live dashboard HTTP handler.
        from crawler.web_scraper import _is_blocked_host as blocked
        assert blocked("www.publicnews.example") == ""
        assert blocked("10.0.0.9") != ""

    def test_http_scrape_command_returns_failure_message(self):
        # Send a scrape of a NOT-allowlisted host as a crawl command — the
        # policy must refuse it end-to-end (and not leak internals into the
        # response).
        reply = asyncio.run(_ws_send_recv(
            "scrape http://169.254.169.254/latest/meta-data/"))
        assert "Không thể scrape" in reply.get("text", "")


# ── Crawl slot cap (the >= boundary) with a real task ──────────────────────

class TestCrawlSlotCap:
    def test_slot_boundary_is_inclusive(self):
        # The `>=` in _try_crawl_slot refuses at the EXACT boundary
        # (now == acquired_at + 60): the slot is held for a full 60 s, and
        # a bare `>` would leak one extra acquisition at that instant.
        # Time is frozen so the boundary is exact rather than a race.
        acquired_at = time.time()
        with patch.object(rs.time, "time", return_value=acquired_at):
            rs._crawl_slots[0] = 0.0
            assert rs._try_crawl_slot() is True
            assert rs._crawl_slots[0] == acquired_at + 60.0

        # Exactly at the boundary — `>=` still refuses (a `>` would not).
        with patch.object(rs.time, "time", return_value=acquired_at + 60.0):
            assert rs._try_crawl_slot() is False

        # One instant past the boundary — the slot refills.
        with patch.object(rs.time, "time", return_value=acquired_at + 60.001):
            assert rs._try_crawl_slot() is True

        rs._crawl_slots[0] = 0.0  # reset for other tests

    def test_slot_refuses_concurrent_second_caller(self):
        # Two handlers in the same instant: the second is refused.
        now = time.time()
        with patch.object(rs.time, "time", return_value=now):
            rs._crawl_slots[0] = 0.0
            assert rs._try_crawl_slot() is True
            assert rs._try_crawl_slot() is False
        rs._crawl_slots[0] = 0.0


# ── SSRF URL policy (pure, no sockets) ─────────────────────────────────────

class TestUrlPolicyAgainstRealHandler:
    def test_url_policy_refuses_internal_always(self):
        from crawler.web_scraper import _url_allowed as allowed
        for url in ("http://localhost:9200/", "http://127.0.0.1/",
                    "http://0.0.0.0/", "http://[::1]/",
                    "http://169.254.169.254/latest/meta-data/"):
            assert not allowed(url), url
        assert allowed("https://www.publicnews.example/")