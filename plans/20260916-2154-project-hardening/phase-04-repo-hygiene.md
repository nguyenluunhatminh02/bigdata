# Phase 04: Repo Hygiene (LOW)

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 4
- **Research:** [researcher-02-frontend-nlp-scripts-deploy.md](../research/researcher-02-frontend-nlp-scripts-deploy.md) — Repo Hygiene
- **Docs:** [SECURITY-CONTRACT.md](../../docs/SECURITY-CONTRACT.md) — secret handling

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-16 |
| **Description** | Delete stray untracked files, document kafka-ssl protection, verify .env rotation note |
| **Priority** | 🟢 LOW |
| **Implementation Status** | NOT STARTED |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. `simulated_producer.log` (1.7MB), `reddit_producer.log` (43KB), `spark_processor.log` (6KB) — stray logs in repo root.
2. `youtube_report.html`, `dashboard-rescored.png` — generated artifacts.
3. `new-ui-snapshot.md` — UI reference; undecided keep/delete.
4. `.env` contains real YouTube API key — **gitignored correctly** but should rotate if repo ever public.
5. `kafka-ssl/` credentials on disk (hardcoded) — gitignored but mount-risk.
6. **All files verified UNTRACKED via `git status`** — safe to delete.

---

## Requirements

- [x] Repo root clean of stray files
- [x] No real secrets in tracked files (only .env and kafka-ssl/, both gitignored)
- [x] .env rotation note documented

---

## Implementation Steps

1. **Delete (verify untracked first):**
   ```bash
   git status --short -- *.log *.html *.png new-ui-snapshot.md
   # expect all '??' (untracked)
   rm simulated_producer.log reddit_producer.log spark_processor.log
   rm youtube_report.html dashboard-rescored.png
   ```
2. **new-ui-snapshot.md:** Ask user (keep as UI reference? delete as stale?)
3. **Document .env rotation:**
   - Add note in STATUS.md: "If repo ever made public, rotate YouTube API key + kafka-ssl admin-secret"
4. **kafka-ssl protection:**
   - Add comment line in `.gitignore` or `docs/`: "NEVER force-add kafka-ssl/ — contains dev credentials"
5. **Verify:**
   - `git status --short` → clean working tree (tracked only)

---

## Todo List

- [ ] Verify untracked status
- [ ] Delete 5 stray files
- [ ] Decide new-ui-snapshot.md fate
- [ ] Document rotation note
- [ ] kafka-ssl protection note

---

## Success Criteria

- `git status --short` → no stray untracked
- Rotation note in STATUS.md
- kafka-ssl force-add warning documented

---

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Deleting a used log | Low | None | All logs from dead processes (only simulated/reddit/spark from older runs) |
| deleting tracked file | None | High | `git status` verification first |

---

## Next Steps

1. User approves
2. Delete + document
3. Proceed to Phase 5 (Frontend polish) or stop