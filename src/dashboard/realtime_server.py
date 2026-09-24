"""
Real-time Dashboard Server with WebSocket + REST API

Features:
  - WebSocket push to browser (no polling)
  - REST API for historical data queries
  - Sentiment KPI streaming (POSITIVE/NEGATIVE/NEUTRAL rates)
  - Anomaly detection (z-score based on rolling window)
  - Auto-refresh every 2s

Development:
    python src/dashboard/realtime_server.py
    -> http://localhost:9000 (React dev) or serves React build if available

Usage:
    pip install websockets
    python src/dashboard/realtime_server.py
"""

import asyncio
import json
import logging
import math
import os
import pathlib
import random
import secrets
import sys
import time
import urllib.parse as parse
from collections import deque
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.request import Request, urlopen

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("realtime_server")

# ── Ensure src/ is on sys.path so imports work regardless of CWD ────────────
_src_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _src_path not in sys.path:
    sys.path.insert(0, _src_path)
    logger.info("Added %s to sys.path", _src_path)

# ── Crawler (dashboard-triggered ingest) ──────────────────────────────────
try:
    from crawler.crawler_service import CrawlerService
    _CRAWL_ENABLED = True
    logger.info("Crawler module loaded")
except ImportError as exc:
    logger.warning("Crawler module not available: %s", exc)
    _CRAWL_ENABLED = False

_raw_es_url     = os.getenv("ES_URL", "http://elasticsearch:9200")
INDEX           = os.getenv("ES_INDEX", "reddit_sentiment_index")
# Loopback-only by default: the dashboard serves a crawl endpoint that made
# the P0-1 SSRF chain reachable from the LAN. Compose overrides WS_HOST for
# the container net; explicit 0.0.0.0 is a conscious operator choice.
WS_HOST         = os.getenv("WS_HOST", "127.0.0.1")
WS_PORT         = int(os.getenv("WS_PORT", "8008"))
POLL_INTERVAL   = float(os.getenv("POLL_INTERVAL", "2.0"))
ANOMALY_WINDOW  = int(os.getenv("ANOMALY_WINDOW", "30"))
ANOMALY_ZSCORE  = float(os.getenv("ANOMALY_ZSCORE", "2.5"))

# --- Auth (env-driven; compose defaults to ON) -------------------------------
# DASHBOARD_AUTH=on (default in docker-compose) + DASHBOARD_TOKEN=<secret>
# requires a bearer token on REST + WS handshake. With auth on but no token
# set, every request is denied (fail closed) and the server logs a warning
# at startup — an "on" deployment is never silently open.
DASHBOARD_AUTH = os.getenv("DASHBOARD_AUTH", "off").lower() in ("1", "true", "yes", "on")
DASHBOARD_TOKEN = os.getenv("DASHBOARD_TOKEN", "")
if DASHBOARD_AUTH and not DASHBOARD_TOKEN:
    logger.warning(
        "DASHBOARD_AUTH=on but DASHBOARD_TOKEN is empty → ALL requests will be "
        "rejected (fail closed). Set a token or turn auth off."
    )

# Auth bootstrap token (same-origin gate): with auth on, the SPA cannot know
# DASHBOARD_TOKEN (it's never shipped to the browser), so the first request
# out of the box would 401 and the dashboard would charge nothing. The static
# UI is served to anyone who can reach the server (loopback / network /
# reverse proxy is the real gate); one random 16-byte token per process is
# exposed via /api/token to anyone who can read index.html, and the SPA sends
# it on every REST + WS request. It is regenerated each server start and
# never persisted or logged.
_AUTH_BOOTSTRAP_TOKEN = secrets.token_urlsafe(16)

# ES basic auth (Phase 6): set ES_USERNAME/ES_PASSWORD when xpack enabled.
ES_USERNAME = os.getenv("ES_USERNAME", "")
ES_PASSWORD = os.getenv("ES_PASSWORD", "")

# Validate ES_URL format
_parsed = parse.urlparse(_raw_es_url)
if not _parsed.scheme or not _parsed.netloc:
    logger.warning("ES_URL '%s' does not look like a valid URL — using default", _raw_es_url)
    ES_URL = "http://elasticsearch:9200"
else:
    ES_URL = _raw_es_url.rstrip("/")

# ---------------------------------------------------------------------------
# Elasticsearch connection pool (reuses HTTP connections across requests)
# ---------------------------------------------------------------------------
try:
    import urllib3
    _es_http = urllib3.PoolManager(
        maxsize=10,
        retries=urllib3.Retry(total=2, backoff_factor=0.5),
        timeout=urllib3.Timeout(connect=5.0, read=10.0),
    )
    _ES_POOL_BACKEND = "urllib3"
except ImportError:
    _es_http = None
    _ES_POOL_BACKEND = "urllib.request"

logger.info("ES pool backend: %s", _ES_POOL_BACKEND)

neg_ratio_buffer = deque(maxlen=ANOMALY_WINDOW)
pos_ratio_buffer = deque(maxlen=ANOMALY_WINDOW)

FRONTEND_DIST = pathlib.Path(__file__).parent / "frontend" / "dist"
FRONTEND_INDEX = FRONTEND_DIST / "index.html"

connected = set()
_client_peak = 0  # track peak concurrent WebSocket clients

# ---------------------------------------------------------------------------
# Elasticsearch helpers
# ---------------------------------------------------------------------------
def _es_headers() -> dict:
    """Headers for ES calls, including basic auth when configured."""
    headers: dict = {}
    if ES_USERNAME:
        import base64
        token = base64.b64encode(f"{ES_USERNAME}:{ES_PASSWORD}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    return headers


def es_post(path: str, body: dict) -> dict:
    """POST to ES with connection pooling when urllib3 is available."""
    url = f"{ES_URL}/{path}"
    headers = {"Content-Type": "application/json", **_es_headers()}
    if _es_http is not None:
        resp = _es_http.request(
            "POST", url,
            body=json.dumps(body).encode(),
            headers=headers,
        )
        return json.loads(resp.data)
    req = Request(url, data=json.dumps(body).encode(), headers=headers)
    with urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())

def es_get(path: str) -> dict:
    """GET from ES with connection pooling when urllib3 is available."""
    url = f"{ES_URL}/{path}"
    headers = _es_headers()
    if _es_http is not None:
        resp = _es_http.request("GET", url, headers=headers)
        return json.loads(resp.data)
    req = Request(url, headers=headers)
    with urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())

def _time_range_query(range_key: str) -> Optional[dict]:
    """Range filter over the ES ``timestamp`` field (long epoch-millis).

    ``timestamp`` is written by Spark from ``created_utc`` via
    ``col("created_utc").cast(TimestampType())`` and elasticsearch-spark
    stores it as a ``long`` milliseconds-since-epoch. ES date-math strings
    (``now-Xm``) are only valid against ``date``-mapped fields — against
    this ``long`` field ES rejects the query with a 400 and every
    aggregation silently reads empty, i.e. all-zero KPI cards while the
    live comments feed keeps working. Bound the range with numeric
    epoch-millis instead.
    """
    if range_key == 'all':
        return None
    minutes_map = {'1m': 1, '5m': 5, '15m': 15, '1h': 60, '24h': 1440, '7d': 10080}
    mins = minutes_map.get(range_key)
    if mins is None:
        return None
    now_ms = int(time.time() * 1000)
    return {"range": {"timestamp": {"gte": now_ms - mins * 60_000, "lte": now_ms}}}

# ---------------------------------------------------------------------------
# ES query functions
# ---------------------------------------------------------------------------
def get_stats(range_key: str = '1m', keyword: Optional[str] = None) -> dict:
    range_q = _time_range_query(range_key)
    query_filter = []
    if range_q:
        query_filter.append(range_q)
    if keyword:
        query_filter.append({"match": {"body": keyword}})
    query = {"size": 0}
    if query_filter:
        query["query"] = {"bool": {"must": query_filter}}
    query["aggs"] = {
            "total": {"value_count": {"field": "sentiment_label.keyword"}},
            # `missing` folds docs with no sentiment_label.keyword into NEUTRAL —
            # without it, per-label counts sum below `total` (the mismatch
            # tracked since Phase 39) and the bars silently ignore documents.
            "labels": {"terms": {"field": "sentiment_label.keyword", "size": 10,
                                 "missing": "NEUTRAL"}},
        "avg_score": {"avg": {"field": "sentiment_score"}},
            "subreddits": {"terms": {"field": "subreddit.keyword", "size": 20},
                           "aggs": {"sentiments": {"terms": {"field": "sentiment_label.keyword", "size": 3,
                                                             "missing": "NEUTRAL"}}}},
    }
    r = es_post(f"{INDEX}/_search", query)
    aggs = r.get("aggregations", {})
    total = aggs.get("total", {}).get("value", 0)
    counts = {}
    for b in aggs.get("labels", {}).get("buckets", []):
        counts[b["key"]] = b["doc_count"]
    subs = {}
    for b in aggs.get("subreddits", {}).get("buckets", []):
        # Per-source sentiment breakdown (Phase 39): aggregate across the whole
        # selected range instead of the latest-N slice the frontend chart used
        # to receive. `total` is the parent term's doc_count — the referential,
        # shard-margin-safe count; per-label numbers come from the sub-agg.
        breakdown = {s["key"]: s["doc_count"] for s in b.get("sentiments", {}).get("buckets", [])}
        subs[b["key"]] = {"total": b["doc_count"], **breakdown}
    return {
        "total": total,
        "positive": counts.get("POSITIVE", 0),
        "negative": counts.get("NEGATIVE", 0),
        "neutral": counts.get("NEUTRAL", 0),
        "avg_score": round(aggs.get("avg_score", {}).get("value", 0) or 0, 4),
        "subreddits": subs,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

def get_comments(limit: int = 10, sentiment: Optional[str] = None,
                 keyword: Optional[str] = None,
                 range_key: Optional[str] = None,
                 offset: int = 0) -> list:
    query = {"size": limit, "from": offset}
    must = []
    range_q = _time_range_query(range_key) if range_key else None
    if range_q:
        must.append(range_q)
    if sentiment and sentiment != 'all':
        must.append({"term": {"sentiment_label.keyword": sentiment}})
    if keyword:
        must.append({"match": {"body": keyword}})
    if must:
        query["query"] = {"bool": {"must": must}}
    else:
        query["query"] = {"match_all": {}}
    query["sort"] = [{"timestamp": {"order": "desc"}}]
    query["_source"] = ["author", "body", "sentiment_label", "sentiment_score", "timestamp",
                        "created_utc", "subreddit", "url", "comment_id", "score", "depth"]
    r = es_post(f"{INDEX}/_search", query)
    out = []
    for h in r.get("hits", {}).get("hits", []):
        src = dict(h["_source"])
        # Crawled articles carry their source URL — surface it as the
        # frontend's existing `source` field so the feed can link back.
        if src.get("url"):
            src["source"] = src["url"]
        # Legacy YouTube docs (pre-Phase-40) carry no url field but their
        # comment_id is deterministic yt_<video_id>_<n> — recover the watch
        # URL so every youtube comment links back, not just re-analyzed ones.
        elif src.get("comment_id", "").startswith("yt_"):
            vid = src["comment_id"].split("_")[1] if "_" in src["comment_id"] else ""
            # Real video ids are 8–16 base64-ish chars; refuse junk like
            # yt_text_0 (pasted-text analysis) so we never fabricate a link.
            if len(vid) >= 8 and vid.isalnum():
                src["source"] = f"https://www.youtube.com/watch?v={vid}"
        # Normalize the long epoch-millis into the ISO `timestamp` string the
        # frontend renders (older docs may only have created_utc float s).
        if src.get("timestamp") is None and src.get("created_utc") is not None:
            try:
                src["timestamp"] = datetime.fromtimestamp(
                    float(src["created_utc"]), tz=timezone.utc).isoformat()
            except (TypeError, ValueError, OSError):
                pass
        out.append(src)
    return out


def get_total_comment_count(range_key: str = 'all') -> int:
    """Total docs matching the range (all ranges when 'all') — drives the
    'all comments' feed + truncation notice.

    The WS payload pushes a windowed slice of comments; this count tells the
    frontend how many comments exist in total so the feed footer is honest.
    """
    try:
        query: dict = {"size": 0}
        range_q = _time_range_query(range_key) if range_key else None
        if range_q:
            query["query"] = range_q
        r = es_post(f"{INDEX}/_search", query)
        return int(r.get("hits", {}).get("total", {}).get("value", 0))
    except Exception:
        return 0

def get_trend(range_key: str = '1h') -> list:
    range_q = _time_range_query(range_key)
    if range_q is None:
        # 'all' has no natural histogram window → last 24h, numeric epoch-millis
        now_ms = int(time.time() * 1000)
        range_q = {"range": {"timestamp": {"gte": now_ms - 1440 * 60_000, "lte": now_ms}}}
    r = es_post(f"{INDEX}/_search", {
        "size": 0,
        "query": range_q,
        "aggs": {
            "timeline": {
                # timestamp is a long epoch-millis field (see _time_range_query),
                # so date_histogram (date-only) would 400 — use numeric histogram
                # with a millis interval; bucket keys are epoch-millis, formatted
                # below exactly as before.
                "histogram": {"field": "timestamp", "interval": 30000},
                "aggs": {
                    "avg_score": {"avg": {"field": "sentiment_score"}},
                    # missing → NEUTRAL stays consistent with get_stats so the
                    # trend chart stack aligns with the KPI breakdown.
                    "labels": {"terms": {"field": "sentiment_label.keyword", "size": 10,
                                         "missing": "NEUTRAL"}},
                },
            }
        },
    })
    buckets = r.get("aggregations", {}).get("timeline", {}).get("buckets", [])
    result = []
    for b in buckets:
        label_counts = {}
        for lb in b.get("labels", {}).get("buckets", []):
            label_counts[lb["key"]] = lb["doc_count"]
        result.append({
            "timestamp": datetime.fromtimestamp(b["key"] / 1000, tz=timezone.utc).isoformat(),
            "avg_score": round(b.get("avg_score", {}).get("value", 0) or 0, 4),
            "positive": label_counts.get("POSITIVE", 0),
            "negative": label_counts.get("NEGATIVE", 0),
            "neutral": label_counts.get("NEUTRAL", 0),
        })
    return result

def get_score_distribution(range_key: str = '1h', keyword: Optional[str] = None) -> list:
    range_q = _time_range_query(range_key)
    query_filter = []
    if range_q:
        query_filter.append(range_q)
    if keyword:
        query_filter.append({"match": {"body": keyword}})
    query = {"size": 0}
    if query_filter:
        query["query"] = {"bool": {"must": query_filter}}
    query["aggs"] = {
        "score_ranges": {
            "range": {
                "field": "sentiment_score",
                "ranges": [
                    {"key": "very_neg", "from": -1.0, "to": -0.6},
                    {"key": "neg", "from": -0.6, "to": -0.2},
                    {"key": "slightly_neg", "from": -0.2, "to": -0.05},
                    {"key": "neutral", "from": -0.05, "to": 0.05},
                    {"key": "slightly_pos", "from": 0.05, "to": 0.2},
                    {"key": "pos", "from": 0.2, "to": 0.6},
                    {"key": "very_pos", "from": 0.6, "to": 1.0},
                ],
            },
        },
    }
    r = es_post(f"{INDEX}/_search", query)
    buckets = r.get("aggregations", {}).get("score_ranges", {}).get("buckets", [])
    return [{"key": b["key"], "count": b["doc_count"]} for b in buckets]

def get_health() -> dict:
    try:
        info = es_get("")
        return {
            "status": "ok",
            "cluster_name": info.get("cluster_name", ""),
            "version": info.get("version", {}).get("number", ""),
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

# ---------------------------------------------------------------------------
# Anomaly detection
# ---------------------------------------------------------------------------
def detect_anomaly(stats: dict) -> Optional[dict]:
    if stats.get("total", 0) == 0:
        return None  # no data in window → cannot detect a spike

    neg_ratio = stats["negative"] / stats["total"]
    pos_ratio = stats["positive"] / stats["total"]
    neg_ratio_buffer.append(neg_ratio)
    pos_ratio_buffer.append(pos_ratio)

    if len(neg_ratio_buffer) < 10:
        return None

    mu = sum(neg_ratio_buffer) / len(neg_ratio_buffer)
    var = sum((x - mu) ** 2 for x in neg_ratio_buffer) / len(neg_ratio_buffer)
    std = math.sqrt(var) if var > 0 else 0.001
    z = (neg_ratio - mu) / std

    if abs(z) > ANOMALY_ZSCORE:
        return {
            "type": "negative_spike" if z > 0 else "positive_surge",
            "zscore": round(z, 2),
            "neg_ratio": round(neg_ratio, 3),
            "message": "Negative spike!" if z > 0 else "Positive surge!",
            "timestamp": stats.get("timestamp", datetime.now(timezone.utc).isoformat()),
        }
    return None

# ---------------------------------------------------------------------------
# Crawl helpers (dashboard-triggered ingest)
# ---------------------------------------------------------------------------

def _handle_crawl_command(text: str) -> dict[str, Any]:
    """Handle a dashboard crawl command (e.g. "crawl AI 3 bài").

    Dispatches to CrawlerService. The async-crawl ack and the sync result
    are both returned as a dict with "text"/"type" keys the ws_handler
    relays to the requesting client (type=crawl_response).
    """
    result = CrawlerService.process_command(text)
    response_text = result.get("text")

    # Keyword crawls burn up to 20 outbound fetches each and anyone holding
    # the WS can trigger them on demand — globally cap concurrency.
    if response_text is None and not _try_crawl_slot():
        return {"text": "⏳ Đang có một lượt crawl khác chạy, đợi ~1 phút rồi thử lại.",
                "type": "crawl_response"}
    # If text is None, the command started an async crawl
    if response_text is None:
        task_id = result.get("task_id", "")
        keyword = result.get("_keyword", "")
        max_results = result.get("_max_results", 5)

        # Spawn the background crawl and schedule the WebSocket push
        _ = asyncio.create_task(
            _run_crawl_and_notify(task_id, keyword, max_results)
        )
        return {"text": f"⏳ Đang crawl **{keyword}** ({max_results} bài)... Tôi sẽ báo khi xong!",
                "type": "crawl_response"}

    return result


async def _run_crawl_and_notify(task_id: str, keyword: str, max_results: int):
    """Run the crawl in executor, then push result to all connected clients."""
    logger.info("Async crawl started: task=%s keyword='%s'", task_id, keyword)

    def _run():
        return CrawlerService._execute_crawl(keyword, max_results, task_id)

    loop = asyncio.get_event_loop()
    from concurrent.futures import ThreadPoolExecutor
    executor = ThreadPoolExecutor(max_workers=2)

    try:
        result = await loop.run_in_executor(executor, _run)
    except Exception as exc:
        logger.error("Async crawl failed: %s", exc)
        result = {
            "text": f"❌ Crawl '{keyword}' thất bại: {exc}",
            "type": "crawl_update",
        }

    # Push result to ALL connected clients (whoever's listening)
    if connected:
        payload = json.dumps(result, default=str, ensure_ascii=False)
        await asyncio.gather(
            *[c.send(payload) for c in connected if c.state == 1],
            return_exceptions=True,
        )
    logger.info("Async crawl done: task=%s", task_id)
def make_payload(stats, comments, anomaly):
    return json.dumps({
        "stats": stats,
        "comments": comments,
        "total": get_total_comment_count(),  # full corpus count, not the windowed push
        "anomaly": anomaly,
        # Server wall clock — the client renders relative timestamps and the
        # 'last {t}' readout without importing the stats block.
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }, default=str)

async def poll_loop():
    logger.info("Polling ES every %.1fs (±20%% jitter)", POLL_INTERVAL)
    consecutive_errors = 0
    poll_count = 0
    while True:
        poll_count += 1
        try:
            stats = get_stats()
            comments = get_comments(limit=50)  # windowed recent comments (latest first)
            anomaly = detect_anomaly(stats)
            msg = make_payload(stats, comments, anomaly)

            client_count = len(connected)
            if connected:
                await asyncio.gather(*[c.send(msg) for c in connected], return_exceptions=True)

            if anomaly:
                logger.warning("ANOMALY: %s (z=%.1f)", anomaly["type"], anomaly["zscore"])

            # Log client count metrics every 10th iteration
            if poll_count % 10 == 0:
                logger.info(
                    "Clients: %d connected | peak=%d | errors=%d",
                    client_count, _client_peak, consecutive_errors,
                )

            consecutive_errors = 0  # reset on success
        except Exception as exc:
            logger.error("Poll: %s", exc)
            consecutive_errors += 1

        # Exponential backoff on consecutive errors + random jitter
        if consecutive_errors > 0:
            delay = min(POLL_INTERVAL * (2 ** consecutive_errors), 60.0)
            if consecutive_errors > 1:
                logger.warning("Backoff: %d errors → waiting %.1fs", consecutive_errors, delay)
        else:
            delay = POLL_INTERVAL

        jitter = delay * 0.2  # ±20 %
        actual_delay = delay + random.uniform(-jitter, jitter)
        await asyncio.sleep(max(actual_delay, 0.5))

# ---------------------------------------------------------------------------
# WebSocket handler
# ---------------------------------------------------------------------------
# Deliberately NOT at the top of the module: `websockets` is a heavy
# dependency and this import is only needed for the live server loop — keep
# module import cheap for the REST-only/test paths. (noqa: I001 — import
# sorting is intentionally overridden here.)
from websockets.server import serve  # noqa: I001


# ── Crawl rate limiting ──────────────────────────────────────────────────
# A keyword crawl burns up to K outbound fetches per command; one client
# spamming "crawl X" in a loop can thrash the crawler and the shared
# urllib3 pool. Process-wide guard: per-connection budget (3 commands /
# 10s); the crawl path below also has its own global concurrency cap.
_CRAWL_BUDGET = 3
_CRAWL_WINDOW_S = 10.0
_crawl_slots = [0.0]  # module-level: token bucket for concurrent keyword crawls


def _crawl_limited(ws) -> bool:
    """True when *ws* is over its crawl budget; records the call otherwise."""
    now = time.time()
    try:
        stamps = ws._crawl_stamps  # type: ignore[attr-defined]
    except AttributeError:
        stamps = deque()
        ws._crawl_stamps = stamps  # type: ignore[attr-defined]
    while stamps and now - stamps[0] > _CRAWL_WINDOW_S:
        stamps.popleft()
    if len(stamps) >= _CRAWL_BUDGET:
        return True
    stamps.append(now)
    return False


def _try_crawl_slot() -> bool:
    """Global 1-concurrent-keyword-crawl cap (rate-limit abuse of 'crawl X').

    Callers run on the single-threaded asyncio loop, so check-and-set is
    atomic; `>=` closes the exact-boundary window where two bursts on the
    same wall-clock second could both acquire the slot.
    """
    now = time.time()
    if _crawl_slots[0] >= now:
        return False
    _crawl_slots[0] = now + 60.0  # one slot, refills after 60s
    return True


async def ws_handler(ws):
    global _client_peak

    # Auth gate on WebSocket handshake. The HTTP layer (:http_handler) ALREADY
    # required a matching subprotocol offer, and _select_ws_subprotocol only
    # echoes matching offers (so ws.subprotocol is either empty or a valid
    # "dashboard-auth.<token>"). This belt-and-suspenders re-check catches
    # any future path that reaches here without the upgrade gate (e.g. an
    # embedded WS without process_request): a socket with an EMPTY
    # subprotocol is always refused, because the SPA forbids it clientside
    # and an empty echo means the handshake never carried the credential.
    if DASHBOARD_AUTH:
        if not _ws_protocol_matches(getattr(ws, "subprotocol", None) or ""):
            logger.warning("WS handshake rejected: missing/invalid subprotocol")
            await ws.close(code=4401, reason="unauthorized")
            return

    connected.add(ws)
    _client_peak = max(_client_peak, len(connected))
    try:
        async for raw in ws:
            # A malformed frame (empty line, oversized after max_size tuning,
            # non-JSON garbage) must not tear the connection loop down — one
            # or two bad frames per client would otherwise churn the whole
            # connection table (and cheaply, unauth'd).
            if not raw:
                continue
            if not _CRAWL_ENABLED:
                continue

            # Parse incoming message
            try:
                msg = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(msg, dict) or msg.get("type") != "crawl":
                continue

            command = msg.get("command", "").strip()
            if not command:
                continue

            # Per-connection crawl budget (anti-DoS): drop the command with a
            # plain 429 text reply instead of running the fetch chain.
            if _crawl_limited(ws):
                try:
                    await ws.send(json.dumps(
                        {"type": "crawl_response",
                         "text": "⏳ Bạn đang gửi quá nhiều lệnh crawl, chờ vài giây rồi thử lại."},
                        ensure_ascii=False,
                    ))
                except Exception:
                    pass
                continue

            logger.info("Crawl[%d chars]: %s", len(command), command[:60])

            # Dispatch directly to the crawler (no chat layer).
            try:
                result = _handle_crawl_command(command)
            except Exception as exc:
                logger.error("Crawl error: %s", exc)
                result = {"type": "crawl_response",
                          "text": f"❌ Lỗi xử lý: {exc}"}

            # Send response to THIS client only
            response_text = result.get("text")
            if response_text:
                payload = json.dumps({
                    "type": result.get("type", "crawl_response"),
                    "text": response_text,
                }, default=str, ensure_ascii=False)
                try:
                    await ws.send(payload)
                except Exception:
                    pass

            # If response_text is None, the command started an async crawl
            # (background tasks send their own crawl_update pushes)

    finally:
        connected.discard(ws)

# ---------------------------------------------------------------------------
# HTTP request router
# ---------------------------------------------------------------------------
MIME_TYPES = {
    ".html": "text/html",
    ".js": "application/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json",
    ".woff2": "font/woff2",
}

def _auth_ok(headers: dict) -> bool:
    """Check bearer token on REST/WS handshake. Open when auth is disabled.

    Uses secrets.compare_digest so a client cannot side-channel the token
    byte-by-byte through response/close timing (Python ``str.__eq__``
    returns on the first differing byte).
    """
    if not DASHBOARD_AUTH:
        return True
    if not DASHBOARD_TOKEN:  # auth on but token unset → deny everything
        return False
    # Case-insensitive header lookup: live websockets `Headers` objects
    # (pass-through from http_handler) do this natively, but ws_handler's
    # dict() round-trip lower-cases every key, and a plain dict's .get is
    # case-sensitive — a valid Bearer token would be rejected on the WS
    # handshake. Resolve the key here once, at the single auth entry point,
    # so every caller (REST + WS) is safe regardless of header conversion.
    auth = ""
    for key, value in (headers or {}).items():
        if str(key).lower() == "authorization":
            auth = value
            break
    if secrets.compare_digest(auth, f"Bearer {DASHBOARD_TOKEN}"):
        return True
    # Accept the per-process bootstrap token the SPA obtained from /api/token.
    # In fail-closed mode (auth=on, token unset) _AUTH_BOOTSTRAP_TOKEN is
    # empty and /api/token never issues it, so this branch can't reopen the
    # gate. The RNG is only ever set on the server, never logged or stored.
    return bool(DASHBOARD_TOKEN) and secrets.compare_digest(
        auth, f"Bearer {_AUTH_BOOTSTRAP_TOKEN}")


_WS_AUTH_PROTOCOL_PREFIX = "dashboard-auth."


def _const_eq(a: str, b: str) -> bool:
    """Constant-time compare that never matches an empty secret.

    ``secrets.compare_digest("", "")`` is True — a footgun for the
    fail-closed modes below, where the empty secret must deny everything.
    """
    return bool(b) and secrets.compare_digest(a, b)


def _ws_protocol_matches(proto: str) -> bool:
    """True when a negotiated/offered subprotocol carries a valid credential.

    The SPA negotiates "dashboard-auth.<rng>" (bootstrap or real token) as
    the WS subprotocol — the browser API cannot set request headers. Only
    values under exactly this prefix are ever compared, and the compare is
    constant-time, so an attacker probing the handshake recovers nothing.
    """
    if not proto.startswith(_WS_AUTH_PROTOCOL_PREFIX):
        return False
    candidate = proto[len(_WS_AUTH_PROTOCOL_PREFIX):]
    return _const_eq(candidate, _AUTH_BOOTSTRAP_TOKEN) or _const_eq(
        candidate, DASHBOARD_TOKEN)


def _ws_subprotocol_ok(request_headers: dict) -> bool:
    """HTTP-layer check of the Sec-WebSocket-Protocol header (upgrade gate).

    Mirrors _auth_ok: only the exact token is compared, in constant time.
    The client may offer several protocols comma-separated; each offer is
    checked, but never logged.
    """
    if not DASHBOARD_AUTH or not DASHBOARD_TOKEN:
        return False
    value = ""
    for key, val in (request_headers or {}).items():
        if str(key).lower() == "sec-websocket-protocol":
            value = val
            break
    return any(
        _ws_protocol_matches(proto.strip())
        for proto in value.split(",") if proto.strip()
    )


def _select_ws_subprotocol(client_subprotocols, server_subprotocols=None):
    """websockets `select_subprotocol` callback — echo an authenticating offer.

    Must return one of the protocols the client actually offered (the
    library aborts the handshake if it returns anything else) or None to
    negotiate no subprotocol. Auth-off servers return None for everyone,
    preserving the pre-auth behavior exactly.
    """
    for offered in client_subprotocols or []:
        if _ws_protocol_matches(offered):
            return offered
    return None


def _upgrade_rejected_headers(reason: str):
    """Response for requests whose upgrade/auth would leak timing.

    The body/status are constant and independent of the presented token, so
    an attacker probing the token gets nothing from the close-frame timing.
    """
    return (401, [("Content-Type", "application/json"), *_CORS_HEADERS],
            json.dumps({"error": reason}).encode())

_CORS_HEADERS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
    ("Access-Control-Allow-Headers", "Content-Type, Authorization"),
]
# The built bundle is self-contained (no external CDNs); this CSP is a
# second layer on top of React's built-in text-node escaping. In the demo
# the analyzer endpoint lives on the fake-ES (:9200), so demo_server sets
# ANALYZE_URL and that origin is added to connect-src; production leaves it
# unset and the CSP stays 'self'-only.
_ANALYZE_ORIGIN = os.getenv("ANALYZE_URL", "")
if _ANALYZE_ORIGIN:
    try:
        _ANALYZE_ORIGIN = parse.urlparse(_ANALYZE_ORIGIN).scheme + "://" + \
            parse.urlparse(_ANALYZE_ORIGIN).netloc
    except Exception:
        _ANALYZE_ORIGIN = ""
_SECURITY_HEADERS = [
    ("Content-Security-Policy",
     "default-src 'self'; connect-src 'self' ws: wss:" +
     (f" {_ANALYZE_ORIGIN}" if _ANALYZE_ORIGIN else "") + "; "
     "script-src 'self'; style-src 'self' 'unsafe-inline'; "
     "img-src 'self' data:; font-src 'self' data:"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
]


async def http_handler(path, request_headers):
    # WebSocket upgrade: reject at the HTTP layer when auth is on, instead of
    # accepting the upgrade and only then closing with 4401. A rejected
    # handshake would let an unauthenticated client time the close frame to
    # recover DASHBOARD_TOKEN byte-by-byte (see _auth_ok). With auth OFF the
    # upgrade is passed through for ws_handler.
    #
    # The browser WebSocket API cannot set an Authorization header, so the
    # SPA carries the bootstrap token in the Sec-WebSocket-Protocol field
    # ("dashboard-auth.<rng>") — never in the URL, so it cannot leak into
    # access logs or browser history. _ws_subprotocol_ok mirrors _auth_ok:
    # only the selected subprotocol is compared, in constant time.
    upgrade = request_headers.get("Upgrade", "").lower()
    if upgrade == "websocket":
        if not DASHBOARD_AUTH:
            return None
        # A credentialed connection carries exactly ONE credential. The
        # subprotocol offer must authenticate even when the header does:
        # the client-side SPA refuses any handshake whose echo is missing
        # (ws.protocol empty), so accepting a header-only connection would
        # leave the socket half-trusted on both ends. _ws_subprotocol_ok
        # returns False when auth is off or the offer is bogus, keeping
        # auth-off pass-through intact.
        if not _ws_subprotocol_ok(request_headers):
            return _upgrade_rejected_headers("unauthorized")
        return None

    # CORS preflight — websockets ≥12 discards the request-line method, so
    # `:method` is never populated. `Access-Control-Request-Method` is present
    # ONLY on browser preflight requests (cross-origin POST with Authorization
    # etc.), so keying on it is exact — no method needed, and the frontend's
    # GET + WS traffic (no ACA-Request-Method) never lands here.
    if request_headers.get("access-control-request-method"):
        return (204, _CORS_HEADERS, b"")

    # Auth gate: protect REST API when enabled. The SPA, with auth on, first
    # fetches /api/token (constant-time check against DASHBOARD_TOKEN) — that
    # one endpoint plus the static UI are intentionally served before the
    # gate so the page can bootstrap and then authenticate itself. The bearer
    # token the SPA sends on every API/WS request is a per-process random,
    # never the real DASHBOARD_TOKEN.

    # Internal forward_auth probe (Caddy -> dashboard, network-internal only):
    # Caddy redirects /api/analyze + /api/clear here to validate the SPA's
    # bearer before proxying. Same auth gate as every REST route. This must be
    # evaluated BEFORE the static/`/` branch so a non-api path never shadows it.
    if path == "/api/auth-check":
        if not _auth_ok(request_headers):
            return (401, [("Content-Type", "application/json")], b"")
        # Caddy reads the 2xx status; no body needed for the probe itself.
        return (200, [("Content-Type", "application/json")], b"")

    if (path == "/" or not path.startswith("/api/")) and FRONTEND_INDEX.exists():
        # Static frontend — served to any client that can reach the server; a
        # request to "/api/..." that is NOT a static file falls through to the
        # API/auth gate below.
        if path == "/":
            return (200, [("Content-Type", "text/html"), *_SECURITY_HEADERS],
                    FRONTEND_INDEX.read_bytes())
        requested = path.lstrip("/")
        # Path traversal guard: `lstrip("/")` keeps any "../" components, and
        # Path.exists()/read_bytes() resolve them at the OS level, so an
        # unresolved `FRONTEND_DIST / "../.env"` would serve arbitrary files.
        # Resolve first, then require the target to stay under dist/.
        file_path = (FRONTEND_DIST / requested).resolve()
        dist_root = FRONTEND_DIST.resolve()
        if file_path.exists() and file_path.is_file() and file_path.is_relative_to(dist_root):
            ext = file_path.suffix
            ctype = MIME_TYPES.get(ext, "application/octet-stream")
            data = file_path.read_bytes()
            return (200, [("Content-Type", ctype), *_SECURITY_HEADERS], data)
        return (200, [("Content-Type", "text/html"), *_SECURITY_HEADERS],
                FRONTEND_INDEX.read_bytes())

    # Same-origin bootstrap: the SPA needs a bearer it can actually use, so
    # serve a per-process random via /api/token. The endpoint sits BEFORE the
    # auth gate on purpose: only clients who can already reach the server and
    # load the page (loopback / network / reverse proxy is the real gate) can
    # read the RNG, and the page performs no authenticated work without it.
    # The RNG is never the real DASHBOARD_TOKEN and is regenerated each start.
    if path.startswith("/api/token"):
        # Fail-closed: with auth on but no token configured, never issue.
        if DASHBOARD_AUTH and not DASHBOARD_TOKEN:
            return (401, [("Content-Type", "application/json"), *_CORS_HEADERS],
                    json.dumps({"error": "unauthorized"}).encode())
        # Auth OFF: keep issuing the per-process bootstrap RNG so the SPA's
        # WS subprotocol handshake still succeeds (it always negotiates
        # "dashboard-auth.<rng>" even when auth is off — see useWebSocket.ts).
        # The RNG is same-origin only and never the real secret.
        # ?token=<real> refreshes after a server restart: the SPA re-boots
        # with the real token once. On success ROTATE the per-process
        # bootstrap, so any bootstrap stolen before the restart dies
        # immediately (the pre-restart RNG is never usable again). The real
        # token is compared in constant time and never logged.
        if "?" in path:
            for part in path.split("?")[1].split("&"):
                if part.startswith("token="):
                    presented = parse.unquote(part[len("token="):])
                    if secrets.compare_digest(presented, DASHBOARD_TOKEN):
                        global _AUTH_BOOTSTRAP_TOKEN
                        _AUTH_BOOTSTRAP_TOKEN = secrets.token_urlsafe(16)
        body = json.dumps({"data": {"token": _AUTH_BOOTSTRAP_TOKEN}}).encode()
        return (200, [("Content-Type", "application/json"), *_CORS_HEADERS], body)

    # API routes — /api/health sits BEFORE the auth gate on purpose: the
    # container healthchecks (dashboard's urllib and caddy's wget) run without
    # a bearer, and the endpoint only mirrors ES liveness — no data, no side
    # effects. Same placement rational as /api/token above.
    if path == "/api/health":
        body = json.dumps(get_health()).encode()
        return (200, [("Content-Type", "application/json"), *_CORS_HEADERS], body)

    # Auth gate: protect REST API when enabled.
    if DASHBOARD_AUTH and not _auth_ok(request_headers):
        return (401, [("Content-Type", "application/json"), *_CORS_HEADERS],
                json.dumps({"error": "unauthorized"}).encode())

    # API routes
    if path.startswith("/api/stats"):
        range_key = "1m"
        if "?" in path:
            qs = path.split("?")[1]
            for part in qs.split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k == "range":
                        range_key = v
        body = json.dumps({"data": get_stats(range_key)}).encode()
        return (200, [("Content-Type", "application/json"), *_CORS_HEADERS], body)

    if path.startswith("/api/comments"):
        limit = 10
        sentiment = "all"
        keyword = None
        range_key = None
        offset = 0
        if "?" in path:
            qs = path.split("?")[1]
            for part in qs.split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k == "limit":
                        # Reject non-integers (bare int() crashed the handler)
                        # and cap the size so one request can't build an
                        # unbounded ES query or a multi-MB response.
                        try:
                            limit = int(v)
                        except ValueError:
                            return (400, [("Content-Type", "application/json"), *_CORS_HEADERS],
                                    json.dumps({"error": "limit must be an integer"}).encode())
                        if limit <= 0 or limit > 500:
                            return (400, [("Content-Type", "application/json"), *_CORS_HEADERS],
                                    json.dumps({"error": "limit must be 1..500"}).encode())
                    elif k == "sentiment":
                        sentiment = v
                    elif k == "q":
                        keyword = v
                    elif k == "range":
                        range_key = v
                    elif k == "offset":
                        try:
                            offset = int(v)
                        except ValueError:
                            return (400, [("Content-Type", "application/json"), *_CORS_HEADERS],
                                    json.dumps({"error": "offset must be an integer"}).encode())
                        if offset < 0 or offset > 9900:
                            return (400, [("Content-Type", "application/json"), *_CORS_HEADERS],
                                    json.dumps({"error": "offset must be 0..9900"}).encode())
        body = json.dumps({"data": get_comments(limit, sentiment, keyword, range_key, offset)}).encode()
        return (200, [("Content-Type", "application/json"), *_CORS_HEADERS], body)

    if path.startswith("/api/scores"):
        range_key = "1h"
        keyword = None
        if "?" in path:
            qs = path.split("?")[1]
            for part in qs.split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k == "range":
                        range_key = v
                    elif k == "q":
                        keyword = v if v else None
        # Cap the bucket count (same pattern as the comments limit above).
        _scores = get_score_distribution(range_key, keyword)
        if isinstance(_scores, list):
            _scores = _scores[:100]
        body = json.dumps({"data": _scores}).encode()
        return (200, [("Content-Type", "application/json"), *_CORS_HEADERS], body)

    if path.startswith("/api/search"):
        keyword = ""
        range_key = "all"
        if "?" in path:
            qs = path.split("?")[1]
            for part in qs.split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k == "q":
                        keyword = v
                    elif k == "range":
                        range_key = v
        if not keyword:
            return (400, [("Content-Type", "application/json"), *_CORS_HEADERS], json.dumps({"error": "missing q param"}).encode())
        stats = get_stats(range_key, keyword)
        comments = get_comments(50, keyword=keyword, range_key=range_key)
        body = json.dumps({"stats": stats, "comments": comments}).encode()
        return (200, [("Content-Type", "application/json"), *_CORS_HEADERS], body)

    if path.startswith("/api/trend"):
        range_key = "1h"
        if "?" in path:
            qs = path.split("?")[1]
            for part in qs.split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k == "range":
                        range_key = v
        body = json.dumps({"data": get_trend(range_key)}).encode()
        return (200, [("Content-Type", "application/json"), *_CORS_HEADERS], body)

    # Fallback: serve the old HTML directly (legacy)
    old_html = pathlib.Path(__file__).parent / "realtime_dashboard.html"
    if path == "/":
        data = old_html.read_bytes() if old_html.exists() else b"Dashboard not found"
        return (200, [("Content-Type", "text/html"), *_SECURITY_HEADERS], data)
    return None

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def main():
    logger.info("=" * 50)
    logger.info("Real-Time Sentiment Dashboard Server")
    logger.info("  Port  : %d (HTTP + WebSocket)", WS_PORT)
    logger.info("  ES    : %s/%s", ES_URL, INDEX)
    logger.info("  Anom  : z>%s (win=%s)", ANOMALY_ZSCORE, ANOMALY_WINDOW)
    if FRONTEND_INDEX.exists():
        logger.info("  Front : React production build")
    else:
        logger.info("  Front : Legacy HTML (run 'npm run build' in frontend/ for React)")
    logger.info("=" * 50)

    async with serve(
        ws_handler, WS_HOST, WS_PORT,
        process_request=http_handler,
        # SPA subprotocol auth for the WebSocket handshake. The websockets
        # lib only invokes our select_subprotocol callback when
        # subprotocols= is non-empty (all paths since v12), so declare the
        # dashboard-auth family as the only negotiable protocol here. On the
        # post-v16 ASGI path the lib validates the callback's return against
        # this list itself (a mismatch aborts the handshake); the callback
        # echoes only offers carrying a valid credential — bogus offers
        # resolve to None and the handshake continues WITHOUT the
        # subprotocol, which the SPA rejects clientside via ws.protocol.
        subprotocols=[_WS_AUTH_PROTOCOL_PREFIX + "*"],
        select_subprotocol=_select_ws_subprotocol,
        # Frames are tiny JSON; 64 KB caps oversized-frame abuse
        # (default is 1 MB) without affecting any legit message.
        max_size=64 * 1024,
    ):
        logger.info("Ready! Dashboard: http://localhost:%d", WS_PORT)
        logger.info("  REST  : http://localhost:%d/api/stats?range=1h", WS_PORT)
        try:
            await poll_loop()
        except asyncio.CancelledError:
            logger.info("Shutdown requested")
        finally:
            # Cleanup connected clients
            if connected:
                await asyncio.gather(
                    *[c.close(code=1001, reason="Server shutting down") for c in connected],
                    return_exceptions=True,
                )
                connected.clear()

if __name__ == "__main__":
    asyncio.run(main())
