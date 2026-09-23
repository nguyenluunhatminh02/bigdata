# Phase 01: Frontend Auth Bypass Fix (CRITICAL)

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 1
- **Research:** [researcher-01-review-synthesis.md](../research/researcher-01-review-synthesis.md) — CRIT-1, CRIT-2
- **Docs:** [SECURITY-CONTRACT.md](../../docs/SECURITY-CONTRACT.md), [ARCHITECTURE.md](../../docs/ARCHITECTURE.md)
- **Dependencies:** None — this is the first phase, runs alone

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-16 |
| **Description** | Fix 4 bare `fetch()` calls that bypass the auth wrapper → dashboard dies with 401 when DASHBOARD_AUTH=on |
| **Priority** | 🔴 CRITICAL |
| **Implementation Status** | NOT STARTED |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. `auth.ts:58` defines `apiFetch()` — adds `Authorization: Bearer <bootstrap>` to requests.
2. `initAuth()` is called ONLY inside `useWebSocket.ts:34` during WS connect.
3. `App.tsx:29,76,129,151` — all 4 REST fetches use bare `fetch()`, NO auth header.
4. Server: `realtime_server.py:91-92` → `if DASHBOARD_AUTH and not _auth_ok(request_headers): return 401` — blocks ALL `/api/*`.
5. `DASHBOARD_AUTH=on` is the DEFAULT (Phase 5 security hardening).
6. Result: trend, scores, comments, search all 401 silently (errors swallowed by `catch { return [] }`). Only WS feed works.
7. **Verified end-to-end** (grep + server code read).

---

## Requirements

- [x] All 4 REST fetches use `apiFetch()` with Authorization header
- [x] Build passes (`tsc -b` + `vite build`)
- [x] No behavior change for WS (already works)
- [x] YouTubeAnalyzer API URL configurable via env var

---

## Architecture

### Current (broken)
```
App.tsx:29   → fetch(/api/trend)        → NO AUTH → 401
App.tsx:76   → fetch(/api/scores)       → NO AUTH → 401
App.tsx:129  → fetch(/api/comments)     → NO AUTH → 401
App.tsx:151  → fetch(/api/search)       → NO AUTH → 401
```

### Target
```
App.tsx:29   → apiFetch(/api/trend)     → AUTH ✓ → data
App.tsx:76   → apiFetch(/api/scores)    → AUTH ✓ → data
App.tsx:129  → apiFetch(/api/comments)  → AUTH ✓ → data
App.tsx:151  → apiFetch(/api/search)    → AUTH ✓ → data
```

---

## Related Code Files

| File | Role |
|------|------|
| `src/dashboard/frontend/src/auth.ts:58` | `apiFetch()` — the fix's main tool |
| `src/dashboard/frontend/src/App.tsx:29,76,129,151` | 4 broken fetches to rewire |
| `src/dashboard/frontend/src/components/YouTubeAnalyzer.tsx:31` | Hardcoded localhost API URL |
| `src/dashboard/frontend/src/hooks/useWebSocket.ts:34` | Correct auth pattern reference |
| `src/dashboard/realtime_server.py:91` | Server-side 401 gate (verification) |

---

## Implementation Steps

1. In `App.tsx`, add import: `import { apiFetch } from './auth';`
2. Swap all 4 `fetch(` → `apiFetch(`:
   - Line 29: `fetch(/api/trend...)` → `apiFetch(/api/trend...)`
   - Line 76: `fetch(/api/scores...)` → `apiFetch(/api/scores...)`
   - Line 129: `fetch(commentsQuery(...))` → `apiFetch(commentsQuery(...))`
   - Line 151: `fetch(/api/search...)` → `apiFetch(/api/search...)`
3. In `YouTubeAnalyzer.tsx`:
   - Replace hardcoded `http://localhost:9200/api/analyze` with:
     `const analyzeUrl = import.meta.env.VITE_NLP_API_URL || '/api/analyze';`
   - Use `apiFetch(analyzeUrl, { method: 'POST', ... })` instead of `fetch`
4. Verify with `grep -r "fetch(" src/dashboard/frontend/src/` — only `apiFetch` remaining (or justified bare fetch)
5. Run `npm run build` (tsc + vite)
6. Run backend test: `pytest tests/test_integration_app.py -k "auth"` to confirm no regression

---

## Todo List

- [ ] Add `apiFetch` import to App.tsx
- [ ] Swap 4 fetches to apiFetch
- [ ] Make YouTubeAnalyzer URL env-configurable
- [ ] Grep-verify zero bare fetch in REST path
- [ ] Frontend build passes
- [ ] Backend integration tests pass

---

## Success Criteria

- `grep -r "fetch(" src/dashboard/frontend/src/App.tsx` → only `apiFetch(` (or justified)
- `npm run build` exits 0
- Dashboard renders trend, scores, comments, search with `DASHBOARD_AUTH=on`

---

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Miss a fetch call | Low | High | Grep verifies coverage |
| apiFetch not exported | None | High | `auth.ts:58` confirmed exported |
| YouTubeAnalyzer no longer works in dev | Low | Low | VITE_NLP_API_URL fallback to `/api/analyze` |
| WS regression | None | Low | WS path untouched |

---

## Security Considerations

- Fix ensures all REST traffic carries bearer token — closes auth-bypass
- YouTubeAnalyzer URL now env-configurable — no hardcoded localhost in prod bundle
- Authorization header is `Bearer <bootstrap>` — bootstrap is per-process random, never the real token

---

## Next Steps

1. User approves phase
2. Implement edits per Todo
3. Run build + integration tests
4. Mark phase done, proceed to Phase 2 (Security hardening)