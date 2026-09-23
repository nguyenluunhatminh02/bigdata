# Phase 04: Docs Sync

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 4
- **Code:** `README.md`, `docs/API.md`, `docs/ARCHITECTURE.md`, `docs/CONTRIBUTING.md`, `docs/STATUS.md`, `docs/DEPLOYMENT.md`, `.env.example`

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-18 |
| **Description** | Replace chatbot documentation with the crawl-action protocol and chart-first dashboard description |
| **Priority** | 🟢 LOW |
| **Implementation Status** | ✅ DONE |
| **Review Status** | ✅ REVIEWED (grep sweep clean, suite green) |

---

## Key Insights

1. `docs/API.md:369-387` documents the chat WS protocol → rewrite to crawl protocol.
2. `README.md:69` "Web Crawler triggered from chatbot" → "triggered from dashboard crawl bar".
3. `docs/ARCHITECTURE.md:174` chatbot engine → crawl service on dashboard.
4. `docs/CONTRIBUTING.md:387` "Adding a New Intent" section → "Adding a crawl command".
5. `docs/STATUS.md` security sections reference chat 429 budget / SSRF guard → reword to crawl action rate limit.
6. `docs/DEPLOYMENT.md` / `.env.example` SSRF + crawl env comments stay (feature remains), only remove chatbot wording.

## Requirements

- [x] No "chatbot" claims in README/docs
- [x] WS protocol documented as crawl-only inbound
- [x] STATUS.md known-limitations updated (chat removed; crawl remains)

---

## Todo List

- [x] API.md WS protocol rewritten (Crawl Commands section)
- [x] README/ARCHITECTURE/CONTRIBUTING updated
- [x] STATUS.md + docker-compose.yml + .env.example wording cleaned
- [x] Final grep clean — only intentional refs remain (subprotocol-reject test candidates, historical "replaces the old chat" comments, STATUS.md bug-story archive)