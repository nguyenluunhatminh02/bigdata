# Phase 01: Backend — Strip Chatbot, Keep Crawl Action

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 1
- **Code:** `src/dashboard/realtime_server.py`, `src/dashboard/chatbot_engine.py` (delete), `src/dashboard/streamlit_app.py`, `docker-compose.yml`
- **Deps:** `src/crawler/` stays (ingest path)

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-18 |
| **Description** | Remove chatbot engine + chat WS protocol; rewire WS inbound to direct crawl commands; keep telemetry broadcast unchanged |
| **Priority** | 🔴 HIGH (blocks frontend) |
| **Implementation Status** | ✅ DONE |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. `realtime_server.ws_handler` currently: parse frame → if `type == "chat"` → `_chat_limited(ws)` budget → `_chat_process(text, stats_fn=..., trend_fn=..., comments_fn=..., anomaly_fn=..., health_fn=..., crawl_fn=_handle_crawl_command)` → echo `chat_response`.
2. `_handle_crawl_command` + `_run_crawl_and_notify` are crawl-only logic chrome owned by the chat layer — they must be retained but reachable without the engine.
3. `chatbot_engine.py` (393 lines) is the intent registry + response builders — deletable as a whole.
4. `src/crawler/crawler_service.py` has its own `__main__` entry for standalone dev runs — keep.
5. `streamlit_app.py` may reference chatbot — check before editing.

## Requirements

- [ ] No `chatbot_engine` import anywhere in src/
- [ ] WS inbound type is `{"type":"crawl","command":"..."}` with per-connection crawl budget
- [ ] SSRF allowlist + global crawl slot cap preserved
- [ ] Broadcast telemetry (`stats/comments/anomaly`) unchanged

---

## Architecture

```
Remove:  _CHAT_ENABLED, _chat_process (engine import), _chat_limited,
         _CHAT_BUDGET, _CHAT_WINDOW_S, chat_response echo path
Keep:    _handle_crawl_command, _run_crawl_and_notify, _try_crawl_slot
Add:     _crawl_limited(ws) — mirror of _chat_limited, same budget shape
New ws_handler inbound:
    {"type":"crawl","command":"crawl AI 3 bài"}
      → _crawl_limited(ws) 429-echo if over budget
      → _handle_crawl_command(command)
      → response frame {"type":"crawl_response","text":...}
```

## Related Code Files

| File | Change |
|---|---|
| `src/dashboard/realtime_server.py` | strip chat import block, budget, echo path; rewire inbound to crawl; add `_crawl_limited`; delete `_chat_*` |
| `src/dashboard/chatbot_engine.py` | **DELETE** |
| `src/dashboard/streamlit_app.py` | remove chatbot mention if present |
| `src/dashboard/__init__.py` | update package docstring |

## Implementation Steps

1. Replace chatbot/crawler import block: keep `from crawler.crawler_service import CrawlerService`, drop engine import.
2. Rewrite `ws_handler` frame loop to only honor `{"type":"crawl","command":...}`.
3. Replace `_chat_limited` with `_crawl_limited` (same deque budget, renamed var `_crawl_stamps`), keep `_try_crawl_slot` global cap.
4. `_handle_crawl_command`: return `{"type":"crawl_response","text":...}` frames; `_run_crawl_and_notify` unchanged (pushes `crawl_update`).
5. Delete `src/dashboard/chatbot_engine.py`.
6. Grep repo for `chatbot_engine` references; clean docs later (Phase 4).

## Todo List

- [ ] Import block stripped
- [ ] ws_handler crawl-only inbound
- [ ] _crawl_limited added, _chat_limited removed
- [ ] chatbot_engine.py deleted
- [ ] streamlit_app/__init__ cleaned
- [ ] grep clean of chatbot_engine refs in src/

## Success Criteria

- WS `{"type":"crawl","command":"crawl AI 3 bài"}` triggers a crawl; `{"type":"chat",...}` is ignored.
- `_try_crawl_slot` still refuses a second concurrent crawl.
- Broadcast `stats/comments/anomaly` frames unchanged.
- Full suite green (after Phase 3 test swaps).

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Something else imports chatbot_engine | Low | Medium | grep sweep + suite |
| Rate limit semantics drift | Low | Low | same deque budget shape |