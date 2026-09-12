#!/usr/bin/env python3
"""
Demo fake-ES server — reads like the real Elasticsearch for the dashboard.

Replaces ES for local demo with the full spark->ES chain down. It re-implements
exactly the aggregation shapes realtime_server.py polls (get_stats /
get_comments / get_trend / get_score_distribution / get_health) over an
in-memory doc store, plus /ingest endpoints to push comments manually.

Endpoints:
  POST /{index}/_search   -> ES-shaped response (the *only* endpoint the
                             dashboard actually polls)
  POST /ingest            -> index one or many comment docs
  POST /ingest_youtube    -> accept analyze_youtube.py --export JSON
  GET  /                  -> status
  GET  /_cluster/health   -> green

Verify shapes against src/dashboard/realtime_server.py:110-287. Run:
  cd scripts && uvicorn demo_fake_es:app --port 9200
"""
import datetime
import json
import os
import re
from collections import Counter
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# Load .env so YOUTUBE_API_KEY is available to /api/analyze even when this
# module is imported before demo_server calls load_dotenv (CWD may differ).
# IMPORTANT: this runs at IMPORT time in-process, and load_dotenv() injects
# EVERY key from .env — including POLL_INTERVAL=2.0, which several
# producers read via `int(os.getenv(...))` → int("2.0") crashes. Restore
# any key load_dotenv added that wasn't already set, so importing this
# module never mutates unrelated env vars (integration-test finding,
# Phase 4: full-suite producers failed only because this module imported
# before them).
try:
    from dotenv import load_dotenv

    _root = Path(__file__).resolve().parent.parent
    _env_before = set(os.environ)
    load_dotenv(_root / ".env")
    for _k in set(os.environ) - _env_before:
        del os.environ[_k]
except Exception:
    pass

app = FastAPI(title="demo-fake-es")

# The dashboard UI lives on :8008 and calls this fake-ES on :9200, so the
# browser needs CORS to allow POST /api/analyze from that origin.
# Origin-restricted + POST-only: this endpoint can drive a real YouTube
# fetch and the NLP pipeline, so no random webpage the operator has open
# may invoke it cross-origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8008", "http://127.0.0.1:8008"],
    allow_methods=["POST"],
    allow_headers=["*"],
)

DOCS: list[dict] = []
SENTIMENTS = ("POSITIVE", "NEGATIVE", "NEUTRAL")
DEFAULT_SUB = "youtube"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _matches(doc: dict, range_key: str | None, keyword: str | None) -> bool:
    """Apply the same bool/must filter semantics as realtime_server."""
    if range_key and range_key != "all":
        mins = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "24h": 1440}.get(range_key, 60)
        ts = doc.get("timestamp", "")
        if ts:
            try:
                dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
                if dt < datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=mins):
                    return False
            except ValueError:
                pass
    if keyword:
        kw = keyword.lower()
        if kw not in (doc.get("body") or "").lower() and kw not in (doc.get("author") or "").lower():
            return False
    return True


@app.post("/{index}/_search")
async def search(index: str, body: dict):
    size = int(body.get("size", 10))
    query = (body.get("query") or {}).get("bool", {})
    must = query.get("must") or []
    range_key = "all"
    keyword = None
    for m in must:
        if isinstance(m, dict) and "range" in m:
            gte = m["range"].get("timestamp", {}).get("gte", "")
            if gte.startswith("now-"):
                range_key = gte[4:].rstrip("m") + "m"
        elif isinstance(m, dict) and "match" in m:
            keyword = m["match"].get("body", "")

    docs = [d for d in DOCS if _matches(d, range_key, keyword)]
    docs.sort(key=lambda d: d.get("timestamp", ""), reverse=True)

    aggs = body.get("aggs") or {}
    result: dict = {
        "took": 1, "timed_out": False,
        "hits": {"total": {"value": len(docs)}, "hits": []},
        "aggregations": {},
    }

    if "total" in aggs:
        result["aggregations"]["total"] = {"value": len(docs)}
    if "labels" in aggs:
        c = Counter(d.get("sentiment_label", "") for d in docs)
        result["aggregations"]["labels"] = {
            "buckets": [{"key": k, "doc_count": v} for k, v in c.items() if k]
        }
    if "avg_score" in aggs:
        scores = [d.get("sentiment_score", 0.0) for d in docs] or [0.0]
        result["aggregations"]["avg_score"] = {"value": sum(scores) / len(scores)}
    if "subreddits" in aggs:
        c = Counter(d.get("subreddit", DEFAULT_SUB) for d in docs)
        result["aggregations"]["subreddits"] = {
            "buckets": [{"key": k, "doc_count": v} for k, v in c.items()]
        }
    if "timeline" in aggs:
        buckets: dict[int, dict] = {}
        for d in docs:
            try:
                ts = datetime.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00"))
            except Exception:
                continue
            key = int(ts.timestamp() // 30 * 30000)
            b = buckets.setdefault(key, {
                "key": key, "doc_count": 0,
                "avg_score": {"value": 0.0}, "labels": {"buckets": []},
            })
            b["doc_count"] += 1
            label = d.get("sentiment_label", "")
            lb = b["labels"]["buckets"]
            existing = next((x for x in lb if x["key"] == label), None)
            if existing:
                existing["doc_count"] += 1
            else:
                lb.append({"key": label, "doc_count": 1})
        result["aggregations"]["timeline"] = {"buckets": [buckets[k] for k in sorted(buckets)]}
    if "score_ranges" in aggs:
        result["aggregations"]["score_ranges"] = {"buckets": [
            {"key": "[-1.0, -0.5)", "from": -1.0, "to": -0.5, "doc_count": 0},
            {"key": "[-0.5, 0.0)", "from": -0.5, "to": 0.0, "doc_count": 0},
            {"key": "[0.0, 0.5)", "from": 0.0, "to": 0.5, "doc_count": 0},
            {"key": "[0.5, 1.0]", "from": 0.5, "to": 1.0, "doc_count": 0},
        ]}
        for d in docs:
            s = d.get("sentiment_score", 0.0)
            for b in result["aggregations"]["score_ranges"]["buckets"]:
                if b["from"] <= s < b["to"]:
                    b["doc_count"] += 1
                    break

    if size > 0:
        result["hits"]["hits"] = [{"_source": d} for d in docs[:size]]
    return result


@app.post("/ingest")
async def ingest(payload: Request):
    data = await payload.json()
    docs = data if isinstance(data, list) else [data]
    for d in docs:
        d.setdefault("timestamp", _now())
        d.setdefault("subreddit", DEFAULT_SUB)
        DOCS.append(d)
    return {"indexed": len(docs), "total": len(DOCS)}


@app.post("/api/analyze")
async def analyze(payload: Request):
    """Paste a YouTube link (or arbitrary text) → real fetch + NLP → ingest.

    Body: {"url": "<YouTube link>", "max_comments": N}  OR  {"text": "..."}
    Requires YOUTUBE_API_KEY in .env for the URL path (see demo_server.py —
    it loads .env before boot). Writes scored comments into DOCS so the
    dashboard's next poll shows them.
    """
    body = await payload.json() if await payload.body() else {}
    url = (body.get("url") or "").strip()
    text = (body.get("text") or "").strip()
    # Default 300; cap at 1000 so a typo can't slam the YouTube API.
    max_comments = min(int(body.get("max_comments") or 300), 1000)

    def analyze_text(t: str) -> dict:
        from nlp.sentiment_service import _analyze as _a
        from nlp.language_router import detect_language
        lang = detect_language(t)
        score, label = _a(t)
        return {"text": t, "lang": "vi" if lang == "VIETNAMESE" else "en",
                "label": label, "score": round(score, 3)}

    try:
        if url:
            import scripts.analyze_youtube as ay
            vid = ay.video_id_from_url(url)
            if not vid:
                return JSONResponse({"error": f"Cannot parse video id from: {url}"}, status_code=400)
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) is None:
                # A real YouTube video id is exactly 11 base64url chars.
                # Anything else here means the input wasn't a YouTube URL at
                # all — refuse before handing it to the YouTube API.
                return JSONResponse({"error": f"Not a valid YouTube URL: {url}"}, status_code=400)
            comments = ay.get_comments(vid, max_comments=max_comments)
            if not comments:
                return JSONResponse({"error": "No comments returned (comments disabled?)."}, status_code=404)
            result = {"video": {"id": vid, "url": url, "fetched": len(comments)},
                      "comments": [analyze_text(c) for c in comments]}
        elif text:
            result = {"video": None, "comments": [analyze_text(text)]}
        else:
            return JSONResponse({"error": "Provide 'url' or 'text'"}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)

    docs = []
    for c in result["comments"]:
        label = (c.get("label") or "NEUTRAL").upper()
        docs.append({
            "author": "YouTube",
            "body": c["text"],
            "sentiment_label": label if label in SENTIMENTS else "NEUTRAL",
            "sentiment_score": float(c.get("score") or 0.0),
            "timestamp": _now(),
            "subreddit": DEFAULT_SUB,
        })
    DOCS.extend(docs)
    summary = {
        "positive": sum(1 for d in docs if d["sentiment_label"] == "POSITIVE"),
        "negative": sum(1 for d in docs if d["sentiment_label"] == "NEGATIVE"),
        "neutral": sum(1 for d in docs if d["sentiment_label"] == "NEUTRAL"),
    }
    return {"video": result["video"], "analyzed": len(docs), "total": len(DOCS), "summary": summary}


@app.post("/ingest_youtube")
async def ingest_youtube(payload: Request):
    data = await payload.json()
    comments = data.get("comments", [])
    docs = []
    for c in comments:
        label = (c.get("label") or "").upper()
        docs.append({
            "author": "YouTube",
            "body": c.get("text", ""),
            "sentiment_label": label if label in SENTIMENTS else "NEUTRAL",
            "sentiment_score": float(c.get("score") or 0.0),
            "timestamp": _now(),
            "subreddit": DEFAULT_SUB,
        })
    DOCS.extend(docs)
    return {"indexed": len(docs), "total": len(DOCS), "video": data.get("video")}


@app.get("/")
async def root():
    return {"name": "demo_fake_es", "docs": len(DOCS)}


@app.post("/reset")
async def reset():
    """Clear the in-memory comment store (demo cleanup)."""
    removed = len(DOCS)
    DOCS.clear()
    return {"removed": removed, "total": len(DOCS)}


@app.get("/_cluster/health")
async def health():
    return {"status": "green", "cluster_name": "demo-fake-es"}
