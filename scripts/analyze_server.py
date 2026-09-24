#!/usr/bin/env python3
"""
Analyzer service — `POST /api/analyze` for the live dashboard / production.

The built dashboard bundle calls `/api/analyze` same-origin, but the
dashboard's websockets server cannot read a request body (websockets <16.1
parse the HTTP head only, and 16.1 raises on Content-Length>0 — see
websockets/http11.py Request.parse). So this standalone FastAPI service owns
the endpoint:

  • Local demo: the dashboard 307-redirects POST /api/analyze here (307
    preserves method + body); CORS allows the :8008 loopback origin (the
    served SPA is hosted by the dashboard).
  • Production: the Caddy reverse proxy routes /api/analyze to this service
    directly — same origin domain, no redirect, no CORS at all.

Pipeline per request:
  1. Parse input — YouTube URL (scripts/analyze_youtube.py), Reddit URL
     (scripts/analyze_reddit.py), or plain text.
  2. Score every comment via sentiment-service `POST /batch_predict` (one
     call, capped at 1000 items — the heavy NLP already lives there).
  3. Bulk-index into the REAL Elasticsearch index so the dashboard poll
     shows the results alongside the streaming corpus.

Env:
  ES_URL            default http://elasticsearch:9200
  ES_INDEX          default reddit_sentiment_index
  ES_USERNAME/PASS  real ES has xpack on
  SENTIMENT_URL     default http://sentiment-service:8000
  YOUTUBE_API_KEY   required for YouTube fetch (loaded from .env by compose)
  ANALYZE_CORS_ORIGINS  comma-separated (default localhost:8008 + 127.0.0.1:8008)

Run:  cd scripts && uvicorn analyze_server:app --host 0.0.0.0 --port 8010
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import re
import time
from pathlib import Path

import httpx
import secrets
from collections import deque
from urllib.error import HTTPError
from fastapi import FastAPI, Request

logger = logging.getLogger("analyzer")
logging.basicConfig(level=logging.INFO)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# ── .env loading (YOUTUBE_API_KEY) — same pattern as demo_fake_es.py ────────
try:
    from dotenv import load_dotenv

    _root = Path(__file__).resolve().parent.parent
    _env_before = set(os.environ)
    load_dotenv(_root / ".env")
    for _k in set(os.environ) - _env_before:
        # YOUTUBE_API_KEY is the whole point of loading .env here. Everything
        # else load_dotenv injected (POLL_INTERVAL=2.0 etc.) is reverted so
        # importing this module never mutates unrelated env vars.
        if _k == "YOUTUBE_API_KEY":
            continue
        del os.environ[_k]
except Exception:
    pass

ES_URL = os.getenv("ES_URL", "http://elasticsearch:9200").rstrip("/")
ES_INDEX = os.getenv("ES_INDEX", "reddit_sentiment_index")
ES_USERNAME = os.getenv("ES_USERNAME", "")
ES_PASSWORD = os.getenv("ES_PASSWORD", "")
SENTIMENT_URL = os.getenv("SENTIMENT_URL", "http://sentiment-service:8000")
# Same-origin in production via the Caddy proxy (no CORS needed on the
# internet path); the allowed origins below cover only the local dev path
# where the dashboard 307-redirects the POST to this service. CORS is a
# browser-enforced gate, never a security boundary — the auth header check
# (_auth_ok) is the real guard on every endpoint.
_CORS_ORIGINS = [
    o.strip() for o in os.getenv(
        "ANALYZE_CORS_ORIGINS",
        "http://localhost:8008,http://127.0.0.1:8008",
    ).split(",") if o.strip()
]

app = FastAPI(title="analyzer")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_methods=["POST", "OPTIONS"],
    allow_headers=["*"],
)

SENTIMENTS = ("POSITIVE", "NEGATIVE", "NEUTRAL")
_YT_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}\Z")
_BODY_CAP = 4000  # sentiment-service TextRequest.max_length=4096

# ---------------------------------------------------------------- rate limit
# Internet-exposed POST endpoint (Cloudflare Tunnel -> Caddy -> analyzer).
# Cheap in-memory sliding window per client IP guards the expensive pipeline
# (YouTube quota / sentiment-service CPU / ES writes): 10 req/60s per IP,
# plus a global 60 req/min cap so many distinct IPs cannot stack up.
_RATE_WINDOW_S = 60.0
_RATE_MAX_PER_IP = 10
_RATE_MAX_GLOBAL = 60
_rate_hits: dict[str, deque] = {}
_rate_global: deque = deque()
import threading as _th
_rate_lock = _th.Lock()


def _rate_limited(request: Request) -> bool:
    """True when the request exceeds the per-IP or global window budget."""
    now = time.monotonic()
    with _rate_lock:
        # Global window
        while _rate_global and now - _rate_global[0] > _RATE_WINDOW_S:
            _rate_global.popleft()
        if len(_rate_global) >= _RATE_MAX_GLOBAL:
            return True
        # Per-IP window
        ip = request.client.host if request.client else "unknown"
        q = _rate_hits.setdefault(ip, deque())
        while q and now - q[0] > _RATE_WINDOW_S:
            q.popleft()
        if len(q) >= _RATE_MAX_PER_IP:
            return True
        # Accept: record after the checks so a rejected request is not counted
        _rate_global.append(now)
        q.append(now)
    return False


# Auth for the analyzer (defense in depth): the Caddy proxy injects
# `X-Analyzer-Token` from the dashboard bootstrap (see Caddyfile forward_auth),
# and the analyzer independently refuses requests without the shared secret.
# ANALYZE_TOKEN comes from compose (${ANALYZE_TOKEN}); when unset the analyzer
# fails closed (denies everything) so a misconfiguration cannot open the
# endpoint — the dashboard bootstrap path requires the real token anyway.
ANALYZE_TOKEN = os.getenv("ANALYZE_TOKEN", "")


def _auth_ok(request: Request) -> bool:
    """Reject unauthenticated POSTs. Empty configured token ⇒ fail closed."""
    if not ANALYZE_TOKEN:
        return False
    presented = request.headers.get("x-analyzer-token", "")
    return secrets.compare_digest(presented, ANALYZE_TOKEN)


def _es_auth_headers() -> dict:
    if not ES_USERNAME:
        return {}
    import base64
    tok = base64.b64encode(f"{ES_USERNAME}:{ES_PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {tok}"}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _append_docs(docs: list[dict]) -> int:
    """Bulk-insert into real ES with the exact doc shape the dashboard reads.

    Returns the corpus doc-count snapshot taken BEFORE the write. The
    dashboard polls every ~2s and re-reads the total itself; reading AFTER
    the insert here would race the dashboard's own refresh and report a
    non-deterministic 'tổng' (the SPA landed on a number that may already
    count the just-inserted rows). Pre-write is deterministic: it equals
    what the dashboard would have shown just before this analyze landed.

    NOTE: synchronous httpx.Client inside an async endpoint blocks the event
    loop. This service runs as a single uvicorn worker and the calls are
    short (bulk POST to a same-network ES); acceptable for this deployment.
    If the analyzer ever needs to scale under concurrent load, swap these
    for `httpx.AsyncClient` + `await`.
    """
    before = _es_total()
    lines: list[str] = []
    for d in docs:
        # Idempotent write: use comment_id as the ES document _id. Re-analyzing
        # the same source (same video/thread) then REPLACES the existing rows
        # instead of appending duplicates — repeat analysis of one video must
        # not double the comment list in the dashboard. Without this, every
        # POST /api/analyze for the same URL bulk-inserts the same
        # yt_<vid>_<i> comment_ids again (verified duplicate bug, fixed here).
        doc_id = d.get("comment_id") or _now_ms()
        lines.append(json.dumps({"index": {"_index": ES_INDEX, "_id": doc_id}}))
        lines.append(json.dumps(d))
    payload = "\n".join(lines) + "\n"
    headers = {"Content-Type": "application/x-ndjson", **_es_auth_headers()}
    with httpx.Client(timeout=60.0) as client:
        r = client.post(f"{ES_URL}/_bulk", content=payload, headers=headers)
        if r.status_code >= 300:
            raise RuntimeError(f"ES bulk failed ({r.status_code})")
        body = r.json()
        if body.get("errors"):
            first = next(
                (it for it in body.get("items", []) if "error" in it.get("index", {})),
                None,
            )
            raise RuntimeError(f"ES bulk item error: {json.dumps(first)[:300]}")
    return before


def _es_total() -> int:
    headers = {"Content-Type": "application/json", **_es_auth_headers()}
    with httpx.Client(timeout=15.0) as client:
        r = client.post(
            f"{ES_URL}/{ES_INDEX}/_search", json={"size": 0},
            headers=headers,
        )
        if r.status_code >= 300:
            return 0
        return int(r.json().get("hits", {}).get("total", {}).get("value", 0))


def _score_texts(texts: list[str]) -> list[dict]:
    """One /batch_predict call → [{score, label, language}], truncating long bodies.

    Timeout: 600s. Analyzer batches up to 300 YouTube comments; with the ONNX
    session pinned to the CPU-quota thread count (see nlp/model_loader.py) a
    full 300-text pass measures ~123s ≈ 0.41s/item (CPU quota 0.5). 120s was
    cutting it within 3s of the ceiling (and the old 16-thread build timed
    out at 123s → 500); 600 leaves comfortable headroom for batch+ES jitter.
    """
    reqs = [{"body": t[:_BODY_CAP], "subreddit": "youtube"} for t in texts]
    with httpx.Client(timeout=600.0) as client:
        r = client.post(f"{SENTIMENT_URL}/batch_predict", json=reqs)
        if r.status_code >= 300:
            raise RuntimeError(
                f"sentiment-service /batch_predict ({r.status_code})")
        rows = r.json()
    out = []
    for row in rows:
        label = (row.get("sentiment_label") or "NEUTRAL").upper()
        out.append({
            "score": float(row.get("sentiment_score") or 0.0),
            "label": label if label in SENTIMENTS else "NEUTRAL",
            "language": row.get("language") or "en",
        })
    return out


def _docs_from_comments(comments: list[dict], scored: list[dict],
                        subreddit: str) -> list[dict]:
    """Build ES docs shaped exactly like spark-written corpus docs."""
    now_ms = _now_ms()
    now_iso = _dt.datetime.now(_dt.timezone.utc).isoformat()
    docs = []
    for i, (c, s) in enumerate(zip(comments, scored)):
        # YouTube records get a canonical watch URL so the dashboard's
        # comments feed can link back (get_comments maps url → source).
        url = c.get("url")
        if not url:
            vid = c.get("video_id")
            if vid:
                url = f"https://www.youtube.com/watch?v={vid}"
        docs.append({
            "comment_id": c.get("comment_id")
                          or f"yt_{c.get('video_id', '')}_{i}",
            "author": c.get("author") or "YouTube",
            "body": c.get("body", ""),
            "sentiment_label": s["label"],
            "sentiment_score": s["score"],
            "language": s["language"],
            "subreddit": subreddit,
            "url": url,
            # timestamp is an epoch-millis long in the real mapping — the
            # dashboard's _time_range_query filters on long millis, so storing
            # ISO-8601 here would make the analyzed comments invisible.
            "timestamp": now_ms,
            "created_utc": now_ms / 1000.0,
            "collected_at": now_iso,
        })
    return docs


def _summary(docs: list[dict]) -> dict:
    return {
        "positive": sum(1 for d in docs if d["sentiment_label"] == "POSITIVE"),
        "negative": sum(1 for d in docs if d["sentiment_label"] == "NEGATIVE"),
        "neutral": sum(1 for d in docs if d["sentiment_label"] == "NEUTRAL"),
    }


@app.post("/api/analyze")
async def analyze(payload: Request):
    if not _auth_ok(payload):
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    if _rate_limited(payload):
        return JSONResponse({"error": "Rate limited"}, status_code=429)
    raw = await payload.body()
    if len(raw) > 1_000_000:
        return JSONResponse({"error": "Request body too large"}, status_code=413)
    try:
        body = json.loads(raw) if raw else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    url = (body.get("url") or "").strip()
    text = (body.get("text") or "").strip()
    try:
        max_comments = min(int(body.get("max_comments") or 300), 1000)
    except (TypeError, ValueError):
        return JSONResponse({"error": "max_comments must be an integer"},
                            status_code=400)

    # ===== Reddit branch — auto-detect, no API key =====
    if url:
        import scripts.analyze_reddit as ar
        if ar.is_reddit_url(url):
            try:
                r = ar.fetch_thread(url)
            except ar.RedditFetchError as exc:
                # RedditFetchError messages are written for the user (e.g.
                # "Reddit blocks datacenter IPs for .json") — no internals,
                # so pass them through for the SPA error display.
                return JSONResponse({"error": str(exc)}, status_code=502)
            comments = [
                {"author": c["author"], "body": c["body"],
                 "comment_id": f"rd_{i}", "score": c.get("score"), "depth": c.get("depth")}
                for i, c in enumerate(r["comments"][:max_comments])
            ]
            notes = {"subreddit": r["meta"]["subreddit"], "title": r["meta"]["title"],
                     "fetched": len(comments)}
            subreddit = "reddit"

            try:
                scored = _score_texts([c["body"] for c in comments])
                docs = _docs_from_comments(comments, scored, subreddit)
                for d, c in zip(docs, comments):
                    d["score"] = c.get("score") or 0
                    d["depth"] = c.get("depth") or 0
                before = _append_docs(docs)
            except Exception:
                # Same 502 contract as the YouTube branch: a sentiment-service
                # outage or ES write failure is a backend problem, not a user
                # input problem — the SPA shows the error, not a crash page.
                logger.exception("Reddit analyze failed")
                return JSONResponse({"error": "Analysis failed"}, status_code=502)
            return {"video": notes, "analyzed": len(docs),
                    "total": before, "summary": _summary(docs)}

    # ===== YouTube or plain text =====
    comments: list[dict] = []
    notes = None
    try:
        if url:
            import scripts.analyze_youtube as ay
            vid = ay.video_id_from_url(url)
            if not vid or _YT_ID_RE.match(vid) is None:
                return JSONResponse(
                    {"error": f"Cannot parse video id from: {url}"}, status_code=400)
            try:
                fetched = ay.get_comments(vid, max_comments=max_comments)
            except HTTPError as exc:
                # YouTube reports the two common failures as HTTP 403:
                #   commentsDisabled (video has comments off) and quota
                #   exhaustion. Both are user-visible, retryable conditions,
                #   not server faults — map them to 4xx so the SPA shows the
                #   real reason instead of a generic 500.
                if exc.code == 403:
                    return JSONResponse(
                        {"error": "YouTube comments disabled or API quota exhausted "
                                  f"(HTTP 403)"}, status_code=403)
                logger.error("YouTube fetch failed (%s)", exc.code)
                return JSONResponse({"error": "YouTube fetch failed"},
                                    status_code=502)
            if not fetched:
                return JSONResponse(
                    {"error": "No comments returned (comments disabled?)."},
                    status_code=404)
            notes = {"id": vid, "url": url, "fetched": len(fetched)}
            comments = [
                {"author": "YouTube", "body": c,
                 "comment_id": f"yt_{vid}_{i}",
                 "video_id": vid}
                for i, c in enumerate(fetched)
            ]
            # Docs carry the canonical watch URL (Phase 40) — the feed then
            # links each comment ↗ back to its video.
        elif text:
            comments = [{"author": "YouTube", "body": text, "comment_id": "text_0"}]
        else:
            return JSONResponse({"error": "Provide 'url' or 'text'"}, status_code=400)
    except Exception:
        logger.exception("Analyze failed")
        return JSONResponse({"error": "Analysis failed"}, status_code=500)

    scored = _score_texts([c["body"] for c in comments])
    docs = _docs_from_comments(comments, scored, "youtube")
    try:
        before = _append_docs(docs)
    except Exception:
        logger.exception("Index failed")
        return JSONResponse({"error": "Index failed"}, status_code=502)

    return {"video": notes, "analyzed": len(docs),
            "total": before, "summary": _summary(docs)}


@app.post("/api/clear")
async def clear(payload: Request):
    """Drop the ES index contents (dashboard Clear button). One query to
    `_delete_by_query` removes analyzed + streamed docs alike; 404 when the
    index does not exist yet is treated as an already-empty state."""
    if not _auth_ok(payload):
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    if _rate_limited(payload):
        return JSONResponse({"error": "Rate limited"}, status_code=429)
    headers = {"Content-Type": "application/json", **_es_auth_headers()}
    try:
        with httpx.Client(timeout=30.0) as client:
            r = client.post(f"{ES_URL}/{ES_INDEX}/_delete_by_query",
                            json={"query": {"match_all": {}}}, headers=headers)
            if r.status_code == 404:
                return {"deleted": 0}
            if r.status_code >= 300:
                logger.error("ES clear failed (%s)", r.status_code)
                return JSONResponse({"error": "Clear failed"}, status_code=502)
            body = r.json()
        return {"deleted": body.get("deleted", 0)}
    except Exception:
        logger.exception("Clear failed")
        return JSONResponse({"error": "Clear failed"}, status_code=502)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("ANALYZER_PORT", "8010")))