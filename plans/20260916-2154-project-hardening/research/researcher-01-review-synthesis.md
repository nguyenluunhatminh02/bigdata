# Research Report 1: Review Synthesis — Architecture, Security, Tests

**Date:** 2026-09-16  
**Source:** 6-agent parallel workflow (architecture-review, security-review, test-review, synthesis + supplementary frontend/NLP agent)  
**Agents used:** workflow architecture, security, test, synthesis agents; supplementary agent (frontend, NLP, scripts, deploy, repo hygiene)

---

## Overall Health Score: 68/100

- Architecture: 7.5/10 (30% weight)
- Security: 8.0/10 (35% weight)  
- Tests: 5.5/10 (35% weight)

---

## Critical Findings (P0 — Fix Immediately)

### CRIT-1: Frontend REST Auth Bypass — 401 on All Main Widgets
**File:** `src/dashboard/frontend/src/App.tsx:29,76,129,151`  
**Severity:** CRITICAL  
**Impact:** Dashboard completely broken when `DASHBOARD_AUTH=on` (the default since Phase 5 security hardening)

**Mechanism:**  
- `auth.ts:58` defines `apiFetch()` — adds `Authorization: Bearer <bootstrap>` header to every request.
- `auth.ts:55` — `initAuth()` is called only inside `useWebSocket.ts:34` during WS connect.
- `App.tsx:29,76,129,151` — all 4 REST data-fetching functions use bare `fetch()` — **zero calls to `apiFetch()`** anywhere in App.tsx.
- `realtime_server.py:91` — `if DASHBOARD_AUTH and not _auth_ok(request_headers): return 401` — blocks ALL `/api/*` routes.
- Result: trend, scores, comments, search all return 401 silently (errors swallowed by `catch { return [] }`). Only WS feed (which correctly uses subprotocol auth) works.

**Confirmed verified:** grep shows `apiFetch` is ONLY defined in auth.ts, NEVER imported/used anywhere else in frontend/.

```typescript
// Current (broken)
const res = await fetch(`/api/trend?range=${range}`);

// Fix (one import + swap per call)
import { apiFetch } from './auth';
const res = await apiFetch(`/api/trend?range=${range}`);
```

### CRIT-2: YouTube Analyzer Hardcoded `http://localhost:9200`
**File:** `src/dashboard/frontend/src/components/YouTubeAnalyzer.tsx:31`  
**Severity:** HIGH  
**Impact:** Broken in any non-localhost deployment; plain HTTP; no auth.

```typescript
// Current
const res = await fetch('http://localhost:9200/api/analyze', { ... });

// Fix: use env var + apiFetch
const analyzeUrl = import.meta.env.VITE_NLP_API_URL || '/api/analyze';
const res = await apiFetch(analyzeUrl, { method: 'POST', ... });
```

### CRIT-3: k8s Secrets Use `REPLACE_ME` Placeholders
**Files:** `k8s/secrets.yaml` (4 services: kafka, elasticsearch, sentiment, spark)  
**Severity:** HIGH  
**Impact:** Any cluster deployment uses empty credentials; Kafka SCRAM + ES auth bypassed.

---

## High Findings (P1)

### HIGH-1: Grafana Default admin/admin in Production
**Files:** `docker-compose.prod.yml` → `monitoring/grafana` service, `k8s/monitoring/grafana-deployment.yaml`  
**Severity:** MEDIUM  
**Fix:** `GF_SECURITY_ADMIN_PASSWORD` from Docker secret + startup sanity check.

### HIGH-2: kafka-ssl Credentials Hardcoded on Disk
**Files:** `kafka-ssl/client_admin.properties`, `kafka-ssl/kafka_jaas.conf`  
**Severity:** MEDIUM  
**Fix:** Generate at deploy time from env vars; never leave plaintext on disk.

### HIGH-3: npm Audit — 2 High CVEs (vite ≤6.4.2 path traversal, nanoid <3.3.18)
**File:** `src/dashboard/frontend/package-lock.json`  
**Severity:** MEDIUM  
**Fix:** `npm update vite nanoid` (patch-level safe upgrades).

### HIGH-4: NLP Thread-Safety Gaps
**Files:** `nlp/model_loader.py` (`VnSentimentModel` singleton), `nlp/language_router.py` (`_load_fasttext()`)  
**Severity:** MEDIUM  
**Fix:** Add `threading.Lock` around singletons; use `lru_cache(1)` for fastText.

### HIGH-5: NLP Numerically Unstable Softmax
**File:** `nlp/model_loader.py:151`  
**Severity:** MEDIUM  
**Fix:** `scipy.special.softmax` or `e = np.exp(row - row.max()); e / e.sum()`.

### HIGH-6: Duplicate `detect_language()` Per Request
**File:** `nlp/sentiment_service.py:125,166`  
**Severity:** MEDIUM  
**Fix:** Thread detection result from `_analyze()` through to `_preprocess_response()`.

---

## Medium Findings (P2)

- React render side-effect: `setAlerts` in render body → move to `useEffect`
- ChatBot 165-line inline `<style>` block re-created every render
- WebSocket reconnect fixed 2s, no exponential backoff
- No AbortController → setState on unmounted component warnings
- k8s secrets placeholder not caught by CI
- CI ruff lint non-blocking (lint debt accumulates)
- Shell scripts missing `chmod +x` and `trap` cleanup
- `benchmark_runner.py` vs `benchmark_table.py` functional overlap
- Avro schema missing versioning field
- No IaC (Terraform/Pulumi) — only markdown deploy docs

---

## Unresolved Questions
1. Is `deploy/cloud/` intended to be production-deployable, or is it documentation-only?
2. Should we migrate from ZooKeeper to KRaft as part of this sprint?
3. Priority of frontend Vitest setup vs. backend Testcontainers?

---

**Researcher note:** All findings were verified against actual source code. CRIT-1 was the most significant — discovered by supplementary frontend agent; main 4-agent workflow (backend-focused) missed it entirely.
