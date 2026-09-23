# Phase 03: Tests — Swap Chat Tests → Crawl Tests

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 3
- **Code:** `tests/test_chatbot.py` (delete), `tests/test_dashboard_server.py`, `tests/test_security.py`, `tests/test_integration_app.py`, `tests/test_streamlit_app.py`

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-18 |
| **Description** | Remove chatbot unit tests; rework WS chat tests into crawl-command tests; integration chat round-trip → crawl round-trip |
| **Priority** | 🔴 HIGH |
| **Implementation Status** | ✅ DONE |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. `tests/test_chatbot.py` tests only the engine intents → delete.
2. `test_dashboard_server.py::TestWsHandler` has `test_ws_handler_chat`, `test_ws_handler_chat_disabled`, `test_ws_handler_chat_error_handled`, `test_ws_handler_empty_message_skipped` — rework to crawl-command equivalents (patch `_handle_crawl_command`).
3. `test_security.py::TestChatRateLimit` + `test_crawl_slot_caps_concurrency` — rename `_chat_limited` → `_crawl_limited`, same boundary semantics.
4. `test_integration_app.py` chat round-trip (`{"type":"chat","message":...}`) → `{"type":"crawl","command":"..."}`; SSRF scrape test already sends `scrape http://169.254...` through chat — becomes crawl command form.
5. `test_streamlit_app.py` — may assert chatbot presence; align if so.

## Requirements

- [ ] `test_chatbot.py` deleted
- [ ] ws_handler tests cover crawl inbound, non-crawl ignored, budget 429, error path
- [ ] Rate-limit tests renamed/rewired, same boundary assertions
- [ ] Integration: live crawl round-trip over real sockets (allowlisted host refused → failure message)
- [ ] Full suite green: 356 baseline − chatbot tests + new crawl tests ≈ ≥ 356

---

## Todo List

- [ ] test_chatbot.py deleted
- [ ] TestWsHandler reworked
- [ ] TestChatRateLimit → TestCrawlRateLimit
- [ ] Integration round-trip rewired
- [ ] streamlit test aligned
- [ ] Full suite green

## Success Criteria

- `pytest tests/ -q` → all pass (chat tests gone, crawl tests in)
- Socket round-trip builds `{"type":"crawl","command":"scrape http://169.254.169.254/..."}` and asserts the SSRF refusal reply.