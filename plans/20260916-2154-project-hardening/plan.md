# Project Hardening Plan

**Created:** 2026-09-16  
**Status:** ✅ ALL PHASES COMPLETE (implemented 2026-09-17)  
**Overall health score:** 68/100 (pre-fix)  
**Research:** 2 reports (review synthesis + frontend/NLP/scripts/deploy findings)

---

## Context

4-agent parallel workflow + supplementary agent completed full project review across architecture, security, tests, frontend, NLP, scripts, deploy, and repo hygiene. Total: ~566K tokens across 6 agents, ~45 tool calls of source-code verification.

**Research reports:**
- [researcher-01-review-synthesis.md](research/researcher-01-review-synthesis.md)
- [researcher-02-frontend-nlp-scripts-deploy.md](research/researcher-02-frontend-nlp-scripts-deploy.md)

---

## Phase Overview

| # | Phase | Priority | Effort | Files touched | Status |
|---|-------|----------|--------|---------------|--------|
| 1 | [P0: Frontend auth bypass fix](phase-01-frontend-auth-bypass.md) | 🔴 CRITICAL | ~30 min | `App.tsx`, `YouTubeAnalyzer.tsx` | ✅ DONE |
| 2 | [P1: Security hardening](phase-02-security-hardening.md) | 🟠 HIGH | ~2 hours | `k8s/secret.yaml`, compose, Grafana | ✅ DONE |
| 3 | [P2: NLP code quality](phase-03-nlp-quality.md) | 🟡 MEDIUM | ~2 hours | `model_loader.py`, `sentiment_service.py`, `language_router.py` | ✅ DONE |
| 4 | [P3: Repo hygiene](phase-04-repo-hygiene.md) | 🟢 LOW | ~10 min | Stray files cleanup | ✅ DONE |
| 5 | [P4: Frontend polish](phase-05-frontend-polish.md) | 🟡 MEDIUM | ~4 hours | `App.tsx`, `ChatBot.tsx`, `useWebSocket.ts`, `tokens.ts` | ✅ DONE |
| 6 | [P5: Script hardening](phase-06-script-hardening.md) | 🟢 LOW | ~1 hour | `bootstrap_kafka_security.sh`, `es_backup.sh` | ✅ DONE |
| 7 | [P6: Documentation sync](phase-07-docs-sync.md) | 🟢 LOW | ~30 min | `README.md`, `STATUS.md` | ✅ DONE |

---

## Recommended Execution Order

**Phase 1 + 3 + 4** (parallel — no dependency between them): Frontend critical fix, NLP quality, repo cleanup. All are independent files. **~35 min total wall clock.**

**Phase 2** (sequential after Phase 1): Security hardening touches deploy config. Need to verify Phase 1 frontend fix is solid first. **~2 hours.**

**Phase 5** (sequential after Phase 1): Frontend polish depends on Phase 1 being correct. **~4 hours.**

**Phase 6 + 7** (parallel, last): Script hardening + docs sync are independent, lowest priority. **~1.5 hours.**

---

## Risk Matrix

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Phase 1 fix misses an auth call | Low | High | Grep verification: confirm 0 bare `fetch(` calls remain after fix |
| k8s secrets fix breaks existing deployments | Low | Medium | Add test: `assert no REPLACE_ME in rendered manifest` |
| NLP thread-safety fix changes behavior | Low | Low | All changes are additive (Lock, not logic change) |
| npm update breaks build | Low | Medium | Run `npm run build` after update; patch-level safe |
| Repo cleanup deletes tracked file | None | None | All files verified untracked before delete |

---

## Success Criteria

Phase 1: `grep -r "bare fetch(" src/dashboard/frontend/src/` returns 0 results; `npm run build` passes; auth test in test_integration_app.py passes.

Phase 2: No `REPLACE_ME` in any rendered k8s manifest; Grafana health endpoint returns non-default status.

Phase 3: All nlp singletons pass `concurrent.futures.ThreadPoolExecutor(max_workers=8)` test.

Phase 4-7: All specified files updated, CI green.

---

## Unresolved Questions
1. Should we add Vitest to the frontend in this sprint, or defer to separate plan?
2. Should kafka-ssl/ credentials be rotated now, or as part of Phase 2?
3. Is new-ui-snapshot.md worth keeping as UI reference?

---

**Next step:** ~~User reviews plan, approves phases, implementation begins.~~ ✅ Implementation complete — all 7 phases verified (see phase files for per-phase verification notes; final numbers: 356 passed / 8 skipped, coverage 51% with `--cov=src --cov=nlp --cov=scripts`, `docker compose config -q` rc=0 on base + cloud-with-env, 0 `REPLACE_ME`, 0 bare `fetch(` in App.tsx).
