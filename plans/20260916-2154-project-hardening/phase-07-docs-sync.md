# Phase 07: Documentation Sync (LOW)

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 7
- **Research:** [researcher-02-frontend-nlp-scripts-deploy.md](../research/researcher-02-frontend-nlp-scripts-deploy.md) — Deploy/Docs section
- **Docs:** [README.md](../../README.md), [STATUS.md](../../STATUS.md), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md)

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-16 |
| **Description** | Sync README/STATUS with the fixes from Phases 1-6; document known limitations honestly |
| **Priority** | 🟢 LOW |
| **Implementation Status** | ✅ DONE (verified 2026-09-18 — gap-closing edits + 3-agent docs audit) |
| **Review Status** | ✅ REVIEWED (audit findings triaged; see Verification notes) |

---

## Key Insights

1. README.md/STATUS.md currently reflect pre-hardening state — need updates for auth fix, k8s secrets change, WS subprotocol auth, script env requirements.
2. Known limitations (Kafka single-broker SPOF, 48% test coverage) should be listed honestly in STATUS.md rather than hidden.
3. Phases 2 (security) changes Grafana/kafka-ssl/k8s behaviors — docs referencing `GF_SECURITY_ADMIN_PASSWORD=admin` or `REPLACE_ME` must be synchronized.
4. Phase 6 changes bootstrap_kafka_security env behavior — RUNBOOK/DEPLOYMENT must show the new env vars.

---

## Requirements

- [x] README quickstart still accurate post-hardening
- [x] STATUS.md lists known limitations honestly
- [x] Deployment docs match new env requirements
- [x] No stale claims (e.g. "auth optional", outdated coverage numbers)

---

## Implementation Steps

1. **Grep for stale claims:**
   ```bash
   grep -rn "REPLACE_ME\|GF_SECURITY_ADMIN_PASSWORD=admin\|admin-secret\|DASHBOARD_AUTH=off" README.md STATUS.md docs/ docker-compose*.yml k8s/ helm/ 2>/dev/null
   ```
2. **README.md:**
   - Update quickstart to mention DASHBOARD_AUTH and bootstrap token flow (if not already documented post-Phase-8b)
   - Note new script env requirements (`ADMIN_PASS`/`CLIENT_PASS`/`BACKUP_DIR`)
3. **STATUS.md:**
   - Add "Known limitations" section: Kafka single-broker SPOF, 48% test coverage, kafka-ssl dev creds, .env rotation warning
   - Mark per-feature status consistent with actual code state
4. **docs/DEPLOYMENT.md + RUNBOOK.md:**
   - k8s: document Sealed Secrets/Vault for secret injection (per Phase 2)
   - Grafana: document `GF_SECURITY_ADMIN_PASSWORD` env requirement
   - Scripts: document `ADMIN_PASS`, `CLIENT_PASS`, `BACKUP_DIR` env vars
5. **Verify:** No stale claims remain; grep from step 1 returns only intended references (docs explaining the past state)

---

## Todo List

- [x] Grep stale claims
- [x] README quickstart updated
- [x] STATUS known-limitations added
- [x] DEPLOYMENT/RUNBOOK synced
- [x] Final grep clean

## Verification notes (2026-09-18)

- **3-agent docs audit** (es-snapshot-docs / security-claims / script-env-contract)
  ran against the full doc set; findings triaged below. Security-claims agent
  was sandbox-blocked from reading the repo, so that sweep was re-run inline
  (all markers clean: `REPLACE_ME` ×0, `optional: true` ×0 in helm/k8s,
  `admin-secret`/`client-secret` hits are deliberate dev-fallback defaults or
  the STATUS rotation warning).
- **13 must-fix findings fixed** — env vars undocumented anywhere:
  `ADMIN_USER`/`CLIENT_USER`/`KAFKA_CONTAINER`/`ZK_CONNECT`/`DEV_MODE`
  (bootstrap), `KIBANA_HOST`/`KIBANA_PORT`/`SPARK_MASTER`/`SPARK_PORT`/
  `HDFS_HOST`/`HDFS_PORT` (health_check), `SPARK_CONTAINER`/`WORKER_CONTAINER`
  (fault_tolerance_demo) — now in `.env.example` (Ops scripts section) +
  RUNBOOK bootstrap/demo sections + DEPLOYMENT env table.
- **3 should-fix findings fixed** — DEPLOYMENT env table `THRESHOLD`→
  `NEG_THRESHOLD_PCT` (25), `WINDOW_MINUTES`→`ALERT_WINDOW` (120s),
  `CHECK_INTERVAL` → 30 (all now match `src/alerting/sentiment_alert.py`).
- **RUNBOOK + DEPLOYMENT snapshot sections rewritten** to the hardened
  `scripts/es_backup.sh` interface: old repo name `es_backup` and old location
  `/usr/share/elasticsearch/backup` replaced with the script defaults
  (`sentiment_backup`, `/usr/share/elasticsearch/data/snapshots`), plus the
  `ES_USERNAME`/`ES_PASSWORD` requirement (compose default `ES_AUTH=true`).
- plan.md Phase 7 was already marked ✅ DONE. History from the pre-audit pass:
  README quickstart (+9), STATUS Known-limitations (+31), RUNBOOK script-env
  note (+3), DEPLOYMENT Sealed Secrets/Vault/ESO (+2).
- Full-suite + config verification for the other phases: 356 passed / 8
  skipped; `docker compose config -q` rc=0 on base / prod / cloud overrides
  (incl. the spark-worker `container_name: !reset null` fix needed for
  `deploy.replicas: 3`); scripts `bash -n` clean ×5, executable ×5.

## Success Criteria

- ✅ `grep -rn "admin-secret\|REPLACE_ME" README.md STATUS.md docs/` — no stale
  hits (only the Security-note/known-limitation sections referencing dev creds
  as a rotation warning, which are intentional)
- ✅ README quickstart works end-to-end with auth on
- ✅ STATUS.md honestly reflects: auth fixed, scripts env-required, known SPOF

---

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Docs drift again | High | Low | One-time sync; note in STATUS.md "last synced" check |
| Overly pessimistic docs | Low | Low | Keep "known limitations" factual, not editorial |

---

## Next Steps

1. User approves
2. Sync docs
3. Final grep verification
4. Plan complete → optional final review pass