# 2026-09-20 — Reddit FILE ingest for the local dashboard

**Status:** done (endpoint + tests green; real stack untouched; demo untouched)

## What the user asked
> "test with 1 reddit file" — feed a LOCAL reddit thread JSON (the shape
> `scripts/analyze_reddit.py::fetch_thread()` produces, saved from an earlier
> run) into the demo dashboard and see sentiment analysis live.

## Gap found (recon)
- Demo (`scripts/demo_fake_es.py`, fake-ES :9200) had **no reddit-file path**:
  `/api/analyze` takes a live **URL** (`{url: reddit_url}` → `scripts/analyze_reddit.py`
  live fetch) or `text`; `/ingest` takes pre-built docs. Nothing accepted a
  **saved reddit file**.
- Real `scripts/analyze_reddit.py::fetch_thread(url)` — line ~97 ff.:
  - requires a **live URL**
  - makes a **network fetch** of `{post_id}.json` (datacenter 403 → old.reddit → 502)
  - requires **no API key** for reddit (unlike YouTube)
- Summary from the live panel (2/3 proposals scored):
  - **Design B (API-first JSON-body endpoint, `POST /api/analyze_reddit_file`) = winner** —
    reuses the exact reddit branch (same doc shape, same summary shape), zero new
    deps, works offline, TestClient-testable. My implementation matches this shape.

## What I implemented — ONE new endpoint in `scripts/demo_fake_es.py`

```python
@app.post("/api/analyze_reddit_file")
async def analyze_reddit_file(payload: Request):
```

**Contract (mirrors `/api/analyze`'s reddit branch exactly):**
- Accepts a full thread `{"meta": {...}, "comments": [...]}` (the
  `fetch_thread()` shape) **or** a bare `{"comments": [...]}`.
- Local file **only** — no network fetch, no API key, works offline.
- Each comment scored by the real NLP pipeline
  (`nlp.sentiment_service._analyze` + `nlp.language_router.detect_language`),
  same `analyze_text` closure as the reddit/URL branch.
- Doc shape **byte-identical** to the live reddit branch:
  `{author, subreddit:"reddit", body, sentiment_label, sentiment_score,
  sentiment_score, timestamp, depth, score}` → `INGEST into DOCS` (in-memory fake-ES).
- Response = exact same envelope as `/api/analyze`:
  `{"video": {...}, "analyzed": N, "total": N, "summary": {positive, negative, neutral}}`.
- `max_comments` honored (default 300, capped 1000).
- Malformed rows (missing/blank `body`) **skipped** — whole file not failed;
  all-malformed → 400 explicit error.
- Author normalized: missing/blank/deleted → `u/[deleted]` (keeps dashboard
  keyword search working).

## Files changed
- `scripts/demo_fake_es.py` — new `POST /api/analyze_reddit_file` endpoint
  (+ analyzers + input validation). Compile OK.
- `scripts/sample_reddit_thread.json` — 4-comment deterministic fixture in the
  exact `fetch_thread()` shape (offline test data).
- `tests/test_demo_reddit_file.py` — 8 tests, all green in isolation:
  - full thread shape → analyzed, summary, exact video meta
  - bare `{"comments": [...]}` → subreddit defaults
  - malformed rows skipped (not fatal)
  - all-malformed → 400
  - `test_vn_comment_scored_vietnamese` — Vietnamese scored POSITIVE (real NLP)
  - missing/invalid JSON → 400

## Verification
```
tests/test_demo_reddit_file.py        → 8 passed, 1 warning
tests/test_integration_app.py::TestDashboardRESTToFakeES::test_health_reports_ok_from_fake_es
                                     → 1 passed (in-process, isolated)
scripts/demo_fake_es.py::py_compile    → OK
End-to-end demo (fake-ES :9200, subprocess)
  POST /api/analyze_reddit_file {"comments":[...]} → 200, analyzed=8
  summary counts POSITIVE=3 NEGATIVE=4 NEUTRAL=1  (real NLP, offline)
```

## Not touched (per standing constraints)
- Real stack (ES/Spark/Kafka/demo_server on :8008/:9200 remapped): **untouched**.
- Live demo self-test (fake-ES :9200, PID 84199; dashboard :8008, PID 84197): **untouched**.
- No new dependencies (`nlp.*` imports are lazy, in-handler).
- `tests/test_integration_app.py` 7 failures = **pre-existing port collision**
  (demo owns 8008/9200; WS/ES-boot integration tests can't bind) — not a
  regression, fails identically on the untouched branch.

## How the user tests with 1 reddit file
```bash
# save a reddit thread (already have one? use scripts/sample_reddit_thread.json)
cd scripts && ../.venv-demo/bin/python analyze_reddit.py "https://www.reddit.com/r/AskReddit/comments/..." > thread.json

# ingest it into the dashboard (offline, no key)
curl -s -X POST http://localhost:9200/api/analyze_reddit_file \
  -H 'Content-Type: application/json' \
  --data-binary @thread.json
# → {"video": {...}, "analyzed": N, "total": N, "summary": {...}}
# dashboard (http://localhost:9200 polls…) refreshes live with the scored comments
```

> Reminder (post-compaction context): the endpoint runs on the **fake-ES demo**
> (:9200) which the user is self-testing; the real dashboard boot (`docker-compose.boot`,
> ES :9201/es remote remap) is a **different, untouched** surface.
