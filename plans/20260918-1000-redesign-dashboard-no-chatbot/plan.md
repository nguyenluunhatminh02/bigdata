# Plan: Redesign Dashboard — Remove Chatbot, Chart-First UI

> Scope approved by user (2026-09-18): "bỏ chatbot đi, thiết kế lại frontend đẹp đẹp cho các biểu đồ hiển thị là được là xong"

## Summary

Remove the natural-language chatbot (Q&A engine + chat UI + chat WS protocol) and
re-imagine the dashboard as a **chart-first, live data wall**: KPI hero row,
trend + distribution + score + source charts, anomaly ticker, live comments feed,
and a direct **crawl bar** (keyword → `{"type":"crawl"}` WS action) that keeps the
existing crawl/ingest capability without the chat layer.

## Phases

| # | Phase | Status |
|---|-------|--------|
| 1 | [Backend: strip chatbot, keep crawl action](phase-01-backend-strip-chatbot.md) | ✅ DONE |
| 2 | [Frontend redesign (chart-first)](phase-02-frontend-redesign.md) | ✅ DONE |
| 3 | [Tests: swap chat → crawl tests](phase-03-tests.md) | ✅ DONE |
| 4 | [Docs sync](phase-04-docs-sync.md) | ✅ DONE |
| 5 | [Verify + full suite](phase-05-verify.md) | ✅ DONE |

## Decisions

- **Keep `src/crawler/`** — it is the ingest path; only the chat *layer* is removed.
- WS stays broadcast-only for `stats/comments/anomaly`; new inbound type `{"type":"crawl","command":"crawl AI 3 bài"}` triggers on-demand crawl (SSRF-guarded, rate-limited as before).
- Chatbot engine (`chatbot_engine.py`), `ChatBot.tsx`, `useChat.ts`, `test_chatbot.py` deleted.
- Frontend redesigned: dark chart-first layout, per-card accent + icon, animated value changes, responsive grid, crawl bar replacing chat bubble.

## Baseline → After

- **Before:** 356 passed / 8 skipped. **After:** 325 passed / 8 skipped (31 chatbot-engine tests removed, crawl tests swapped in).
- `npm run build` clean (847 modules); `docker compose config -q` green for base / prod (merged) / cloud.