# Research Report 2: Frontend, NLP, Scripts, Deploy Findings

**Date:** 2026-09-16  
**Agent:** Supplementary driver (frontend/NLP/scripts/deploy/repo hygiene)

---

## Summary

Supplementary agent scanned frontend (`src/dashboard/frontend/`), `nlp/`, `scripts/`, `deploy/`, `k8s/`, and repo hygiene. Weakest module: frontend (6/10). Healthiest: scripts (8/10), deploy docs (8/10).

---

## Frontend React — Health 6/10

### Strengths
- TypeScript strict, 0 tsc errors
- Auth design: bootstrap token from `/api/token`, real secret never shipped to client
- Token rides `Sec-WebSocket-Protocol` — never in URL
- Design tokens (deuteranope-friendly palette), `as const` types
- PWA support (service worker + manifest)
- Zero XSS vectors: no `dangerouslySetInnerHTML`, no `innerHTML`, no `eval`
- Feed dedup via useReducer keyed on body text
- Vite build: recharts split into 552kB lazy chunk

### Findings
| Sev | Finding | File:Line |
|-----|---------|-----------|
| HIGH | 4 bare `fetch()` — bypass `apiFetch()` → 401 when auth on | App.tsx:29,76,129,151 |
| HIGH | Hardcoded `http://localhost:9200/api/analyze` | YouTubeAnalyzer.tsx:31 |
| MED | Zero tests (22 source files, no test runner) | frontend/ |
| MED | `setAlerts` side-effect in render body | App.tsx:209-215 |
| MED | 165-line inline `<style>` block | ChatBot.tsx:172-336 |
| MED | npm audit: vite ≤6.4.2 path traversal (high), nanoid <3.3.18 (high), 2 moderate | package-lock.json |
| LOW | WS reconnect fixed 2s — no exponential backoff | useWebSocket.ts |
| LOW | No AbortController | App.tsx |
| LOW | Duplicate hex colors (not using tokens) | Header/ChatBot/SentimentTrendChart |

---

## NLP Module — Health 7/10

### Strengths
- Graceful degradation: missing models/libs → sensible fallbacks
- Zero secrets, env-driven config
- Prometheus metrics (request duration, language distribution, fallback reasons)
- Vietnamese NLP: accent guard, collocation, teencode
- models/finetuned/ empty on disk (no binaries in git)

### Findings
| Sev | Finding | File |
|-----|---------|------|
| MED | `VnSentimentModel` singleton not thread-safe (no Lock) | model_loader.py |
| MED | `_load_fasttext()` global not thread-safe | language_router.py |
| MED | `detect_language()` called twice per request | sentiment_service.py:125,166 |
| MED | `batch_predict` docstring claims async — sequential loop | sentiment_service.py |
| MED | Softmax without log-sum-exp → overflow risk | model_loader.py:151 |
| LOW | `id2label` hardcoded — model switch → wrong labels silently | model_loader.py |
| LOW | No shuffle before train/test split | prepare_vn_data.py |
| LOW | vaderSentiment missing from nlp/requirements.txt | fallback.py |

---

## Scripts — Health 8/10

**Strengths:** `set -euo pipefail`, env-var config, zero hardcoded secrets, idempotent ops, good error handling.

| Sev | Finding | File |
|-----|---------|------|
| MED | Default dev creds `admin-secret`/`client-secret` as fallback | bootstrap_kafka_security.sh:36-38 |
| MED | Hardcoded BACKUP_DIR | es_backup.sh:21 |
| LOW | 4 shell scripts not executable, no `trap` cleanup | scripts/ |
| LOW | benchmark_runner.py vs benchmark_table.py overlap | scripts/ |
| LOW | Python 3.10+ union syntax not documented | scripts/*.py |

---

## Deploy & Schemas — Health 8/10

**Strengths:** $100/month cost doc, secret hygiene, TLS docs, dual-write migration pattern.

| Sev | Finding | File |
|-----|---------|------|
| MED | Avro schema no versioning field | schemas/social_media_message.avsc |
| LOW | deploy/cloud/ markdown only, no IaC | deploy/cloud/ |
| LOW | Caddyfile no explicit TLS (auto-provisioned) | deploy/cloud/Caddyfile |

---

## Repo Hygiene — 7/10

### Tracked junk risk
- `kafka-ssl/client_admin.properties` + `kafka_jaas.conf` — hardcoded creds on disk, docker-compose mounts them
- `.env` contains real YouTube API key — gitignored but should rotate if repo ever public

### Cleanup needed
| File | Size | Action |
|------|------|--------|
| simulated_producer.log | 1.7MB | delete |
| reddit_producer.log | 43KB | delete |
| spark_processor.log | 6KB | delete |
| youtube_report.html | 4KB | delete |
| dashboard-rescored.png | 148KB | delete |

### Good
- `.gitignore` correctly excludes data/* (1.7GB), *.log, *.png, node_modules, kafka-ssl/
- No large binaries in git history

---

## Cross-checks
- ✅ `apiFetch` defined but unused: grep returns 1 match (definition only)
- ✅ Server-side: `http_handler` line 91-92 → 401 on all /api/* when DASHBOARD_AUTH=on
- ✅ WS path works: subprotocol auth correct, initAuth called in useWebSocket
- ✅ `DASHBOARD_AUTH=on` is default (SECURITY-CONTRACT + STATUS)
- ✅ Impact: REST widgets dead (401), only WS feed survives = dashboard half-broken

---

## Unresolved Questions
1. Should new-ui-snapshot.md be kept or deleted?
2. Is VITE_NLP_API_URL the right env var name for YouTubeAnalyzer?
3. Does repo want PWA service worker kept long-term?