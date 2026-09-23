# Phase 05: Verify + Full Suite

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 5
- **Deps:** Phases 1-4

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-18 |
| **Description** | Rust-checks every seam after the chatbot removal + frontend redesign |
| **Priority** | 🔴 HIGH |
| **Implementation Status** | ✅ DONE |
| **Review Status** | ✅ REVIEWED |

---

## Verification Steps

1. [x] `pytest tests/ -q` full suite — **325 passed / 8 skipped** (10.7s; chatbot tests gone, crawl tests in).
2. [x] `cd src/dashboard/frontend && npm run build` — tsc + vite clean (847 modules, 2.16s).
3. [x] `docker compose config -q` base ✅, prod (merged: base+prod) ✅, cloud (standalone) ✅.
4. [x] grep sweeps:
   - `chatbot_engine` ×0 in src/ tests/ (only stale egg-info build artifact, untracked)
   - `"type": "chat"` ×0 in src frontend; `chat_response` ×0 in crawler
   - `_chat_limited|_CHAT_BUDGET|_chat_stamps` ×0 (now `_crawl_*`)
   - `ChatBot|useChat` ×0 in frontend/src
   - Remaining "chat" hits are intentional: subprotocol-rejection test strings (`tests/test_security.py:308-339`), the "old chat frame is ignored" test (`test_dashboard_server.py:745-748`), and historical-context comments ("replaces the old chat UI").
5. [x] Compose dashboard service still carries `CRAWL_ALLOWED_HOSTS` SSRF notes (wording rewritten to crawl).
6. [x] plan.md + phase statuses → DONE.

## Success Criteria

- [x] Full suite green (325/8)
- [x] Frontend production build clean
- [x] Compose config green (base/prod/cloud)
- [x] grep sweeps clean — chatbot fully removed; only intentional test stubs + explanatory comments remain