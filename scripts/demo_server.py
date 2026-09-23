#!/usr/bin/env python3
"""
Demo server — paste a YouTube link → fetch real comments → sentiment → dashboard.

Starts two things, end-to-end on this host, WITHOUT the real ES/Spark/HDFS
chain (which is down):

  1. fake-ES + analyzer (FastAPI on :9200, as a SUBPROCESS):
       - re-implements the exact ES shapes realtime_server polls
         (see demo_fake_es.py) over an in-memory doc store;
       - POST /api/analyze  {"url": "<YouTube link>", "max_comments": N}
             → fetches REAL comments from YouTube via YOUTUBE_API_KEY (.env)
             → scores with the NLP pipeline (nlp.sentiment_service._analyze +
               nlp.language_router)
             → ingests into the store → dashboard refreshes live
         POST /api/analyze  {"text": "..."}  → paste-text (works offline).
  2. the real dashboard (src.dashboard.realtime_server, :8008) — WebSocket +
     REST + React dist — with es_get/es_post patched to call the fake-ES.

Why a subprocess for fake-ES: the dashboard's patched es_post/es_get are
blocking urllib calls made from its own asyncio loop. An in-process fake-ES
on the same loop deadlocks (it can't answer while the loop is blocked), so
the poll backs off with "timed out". A separate process has its own loop
and answers in ms.

The dashboard code is otherwise untouched (same UI, same WS protocol, same
stats shape). When the real cluster is up, you stop this demo and run the
normal pipeline instead — /api/analyze is not needed (Spark does the scoring).

Env knobs (defaults in brackets):
  DEMO_PORT    [:8008]   dashboard listen port   → WS_PORT for the dashboard
  FAKE_ES_PORT [:9200]   fake-ES listen port     → ES_URL / _FAKE for it
  DASHBOARD_AUTH defaults to off here (explicit "on" is respected).

Usage:
  .venv-demo/bin/python scripts/demo_server.py          # after a venv build
  FAKE_ES_PORT=9210 DEMO_PORT=8010 \
    .venv-demo/bin/python scripts/demo_server.py        # non-default ports
"""
import asyncio
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

os.environ.setdefault("ES_INDEX", "reddit_sentiment_index")
# NOTE: ES_URL / WS_PORT / DASHBOARD_AUTH are bridged from DEMO_PORT /
# FAKE_ES_PORT in section 2 below (must happen BEFORE importing
# realtime_server, which freezes them at import time).

# ---------------------------------------------------------------------------
# 1) Analyzer helpers (NLP + YouTube fetch)
# ---------------------------------------------------------------------------
def _analyze(text: str) -> dict:
    from nlp.sentiment_service import _analyze as _a
    from nlp.language_router import detect_language
    lang = detect_language(text)
    score, label = _a(text)
    return {
        "text": text,
        "lang": "vi" if lang == "VIETNAMESE" else "en",
        "label": label,
        "score": round(score, 3),
    }


def _fetch_youtube(url: str, max_comments: int) -> dict:
    import scripts.analyze_youtube as ay
    vid = ay.video_id_from_url(url.strip())
    if not vid:
        raise ValueError(f"Cannot parse video id from: {url}")
    comments = ay.get_comments(vid, max_comments=max_comments)
    if not comments:
        raise ValueError("No comments returned (video may have comments disabled).")
    return {"video": {"id": vid, "url": url, "fetched": len(comments)},
            "comments": [_analyze(c) for c in comments]}


# ---------------------------------------------------------------------------
# 2) Boot realtime_server patched to the fake-ES
# ---------------------------------------------------------------------------
# realtime_server freezes WS_PORT / ES_URL / DASHBOARD_AUTH at import, so
# bridge the demo knobs BEFORE importing it. Explicit environment wins
# (setdefault never overrides), demo defaults beat .env (load_dotenv below
# does not override either):
#   DEMO_PORT    → WS_PORT       (dashboard listen port, default 8008)
#   FAKE_ES_PORT → ES_URL / _FAKE (fake-ES port, default 9200)
#   DASHBOARD_AUTH defaults to off for local demo (explicit on is respected).
os.environ.setdefault("WS_PORT", os.environ.get("DEMO_PORT", "8008"))
_FAKE_PORT = os.environ.get("FAKE_ES_PORT", "9200")
os.environ.setdefault("ES_URL", f"http://127.0.0.1:{_FAKE_PORT}")
os.environ.setdefault("DASHBOARD_AUTH", "off")
# The frontend bundle points the analyzer at the fake-ES, so the CSP served
# with the dashboard page must allow that origin (connect-src). Do the same
# here so the static response's CSP matches what the SPA actually calls.
os.environ.setdefault("ANALYZE_URL", f"http://127.0.0.1:{_FAKE_PORT}/api/analyze")

import src.dashboard.realtime_server as rts  # noqa: E402

_FAKE = f"http://127.0.0.1:{_FAKE_PORT}"


def _es_call(path: str, method: str = "GET", body: dict | None = None) -> dict:
    url = f"{_FAKE}/{path.lstrip('/')}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def _es_post(path: str, body: dict) -> dict:
    return _es_call(path, "POST", body)


def _es_get(path: str) -> dict:
    return _es_call(path, "GET")


rts.es_post = _es_post
rts.es_get = _es_get


# ---------------------------------------------------------------------------
async def main():
    port_fake = int(os.environ.get("FAKE_ES_PORT", "9200"))
    port_dash = int(os.environ.get("DEMO_PORT", "8008"))

    # Read YOUTUBE_API_KEY from .env so the analyzer has it
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:
        pass

    print("\n🧪 Demo (fake-ES subprocess + real dashboard, key from .env)")
    print(f"   fake-ES+analyze : http://localhost:{port_fake}  (POST /api/analyze)")
    print(f"   dashboard       : http://localhost:{port_dash}")
    print(f"   React dist      : {'PRESENT' if Path(rts.FRONTEND_DIST).exists() else 'MISSING'}")
    yt_key = os.getenv("YOUTUBE_API_KEY", "")
    print(f"   YOUTUBE_API_KEY : {'set (' + yt_key[:6] + '...)' if yt_key and 'your_' not in yt_key else 'MISSING/placeholder'}")
    print()

    # NOTE: fake-ES runs as a SEPARATE PROCESS (not an in-loop uvicorn
    # task). Reason: rts.es_post/es_get are blocking urllib calls made
    # from the dashboard event loop; with an in-process fake-ES on the
    # same loop the poll deadlocks (fake-ES can't answer while the loop
    # is blocked → poll "timed out" + backoff). A subprocess has its own
    # loop so requests answer in ms.
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT) + (os.pathsep + os.environ["PYTHONPATH"]
                                   if os.environ.get("PYTHONPATH") else ""),
    }
    fake_proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "uvicorn", "demo_fake_es:app",
        "--app-dir", str(ROOT / "scripts"),
        "--host", "127.0.0.1", "--port", str(port_fake),
        "--log-level", "warning",
        env=env, stdout=None, stderr=None,
    )
    # Give fake-ES a moment to bind before the dashboard starts polling.
    await asyncio.sleep(2.0)

    try:
        await rts.main()  # holds serve + poll_loop; Ctrl-C to stop
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        try:
            fake_proc.terminate()
            await asyncio.wait_for(fake_proc.wait(), timeout=10)
        except Exception:
            try:
                fake_proc.kill()
            except Exception:
                pass


if __name__ == "__main__":
    asyncio.run(main())