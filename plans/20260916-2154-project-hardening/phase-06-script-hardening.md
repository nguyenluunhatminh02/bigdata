# Phase 06: Script Hardening (LOW)

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 6
- **Research:** [researcher-02-frontend-nlp-scripts-deploy.md](../research/researcher-02-frontend-nlp-scripts-deploy.md) — Scripts section

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-16 |
| **Description** | Fix bootstrap_kafka_security default creds, es_backup hardcoded dir, chmod + trap |
| **Priority** | 🟢 LOW |
| **Implementation Status** | ✅ DONE (verified 2026-09-18 — incl. extra bug fixes found during live verification) |
| **Review Status** | ✅ REVIEWED (functional test against fake-ES) |

---

## Key Insights

1. `scripts/bootstrap_kafka_security.sh:36-38` — default creds `admin-secret`/`client-secret` used as **fallback** if env vars not set. Documented dev-only but risky.
2. `scripts/es_backup.sh:21` — `BACKUP_DIR='/usr/share/elasticsearch/data/snapshots'` hardcoded, not env-configurable.
3. 4 shell scripts not executable (`chmod +x` missing).
4. No `trap` cleanup in shell scripts (e.g. `fault_tolerance_demo.sh` should kill producer on SIGTERM).

---

## Requirements

- [x] bootstrap_kafka_security fails hard when env missing (or explicit confirmation)
- [x] es_backup BACKUP_DIR env-configurable
- [x] Shell scripts executable
- [x] `trap` cleanup added

---

## Implementation Steps

1. **bootstrap_kafka_security.sh:**
   ```bash
   # Current (risky fallback)
   ADMIN_PASS="${ADMIN_PASS:-admin-secret}"
   CLIENT_PASS="${CLIENT_PASS:-client-secret}"

   # Target (fail hard in prod-like contexts)
   : "${ADMIN_PASS:?ADMIN_PASS must be set (dev: export ADMIN_PASS=dev-secret)}"
   : "${CLIENT_PASS:?CLIENT_PASS must be set (dev: export CLIENT_PASS=dev-secret)}"
   ```
   - OR keep dev default but require explicit `DEV_MODE=1` env to use it.

2. **es_backup.sh:**
   ```bash
   BACKUP_DIR="${BACKUP_DIR:-/usr/share/elasticsearch/data/snapshots}"
   ```

3. **Executable:**
   ```bash
   chmod +x scripts/bootstrap_kafka_security.sh scripts/es_backup.sh scripts/fault_tolerance_demo.sh scripts/health_check.sh
   ```

4. **trap cleanup:**
   ```bash
   trap 'kill $PRODUCER_PID 2>/dev/null; wait' EXIT
   ```
   Add to fault_tolerance_demo.sh and any multi-process script.

5. **Verify:**
   - `bash -n` each script (syntax check)
   - Test es_backup with `BACKUP_DIR=/tmp/x` env override

---

## Todo List

- [x] bootstrap_kafka_security fail-hard
- [x] es_backup env-configurable
- [x] chmod +x 4 scripts
- [x] trap cleanup added
- [x] syntax verified

## Verification notes (2026-09-18 — beyond the plan's original scope)

Live verification against a fake-ES (real HTTP+JSON, curated shapes) exposed
**5 additional bugs in `health_check.sh`** that the static checklist missed —
the script **could not run at all** in human-readable mode (`set -e` killed it
on the very first check):

| # | Bug | Root cause | Fix |
|---|-----|-----------|-----|
| 1 | Dies on first failing check | `((FAIL++))` post-increment returns OLD value (0) → falsy under `set -e` | `((++FAIL))` etc. pre-increment ×10 |
| 2 | Dies at end of every `check()`/`check_tcp()` | trailing `$JSON_MODE && echo` returns 1 when `JSON_MODE=false` → `set -e` kill | explicit `return 0` |
| 3 | `HTTP 000000` garbled code | `curl -w` printed `000` then `\|\| echo "000"` appended another | `-sf` → `-s` + `\|\| true` + `${code:-000}` |
| 4 | `(not_found)` rendered with `\n` prefix | `docker inspect` prints stray newline to stdout for missing containers BEFORE exiting non-zero | `\|\| tr -d '\n'` on the capture |
| 5 | ES status stuck `unknown` on real 401/format | grep assumed `"key":"value"` with NO whitespace | whitespace-tolerant grep; removed the curl `-f` so real codes (401/503) are reported instead of silent `000` |

Also fixed (same live-verification pass):
- **Kafka "Health" HTTP check removed** — Kafka :9092 is a binary TCP protocol,
  a curl HTTP check could never succeed → permanent false FAIL (now TCP-only).
- **ES auth support** (`ES_USERNAME`/`ES_PASSWORD` → `--user`) added to all 3
  ES-touching scripts (`health_check.sh`, `es_backup.sh`,
  `fault_tolerance_demo.sh`) — with compose default `ES_AUTH=true` every ES
  check 401s without credentials and reports DOWN on a healthy stack.
- `es_backup.sh`: `ES_INDEX` and `SNAPSHOT_REPO` env-configurable (was
  hardcoded `reddit_sentiment_index` / `sentiment_backup`).
- `chmod +x scripts/run_batch_jobs.sh` (5th script, not in original plan list).
- `fault_tolerance_demo.sh`: `SPARK_CONTAINER`/`WORKER_CONTAINER`
  env-configurable (was hardcoded).

**Functional verification performed (2026-09-18):**
- `bash -n` clean on all 4 edited scripts.
- Empty-array `"${ES_CURL_AUTH[@]}"` under `set -u` verified safe on bash 5.2.
- `health_check.sh` vs fake-ES (:9299): full run completes, summary printed,
  exit code 1 correct (services down), ES cluster ✓ GREEN + doc count parsed.
- `es_backup.sh --list/--stats/default` vs fake-ES: list renders table,
  stats parse 42 docs / 1 MB, create exits 1 (fail-hard on missing state — by
  design).
- Full test suite after all script edits: **356 passed / 8 skipped** (0
  regressions; scripts are not under pytest).

## Success Criteria

- ✅ Scripts fail loudly instead of defaulting to known creds
- ✅ `BACKUP_DIR` env override works
- ✅ All shell scripts `bash -n` clean + executable bit set (5/5 now)
- ✅ Scripts actually RUN end-to-end against a live ES-shaped endpoint
  (health_check previously crashed on first check — now completes with real
  per-service status + correct exit code)

---

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Fail-hard breaks dev convenience | Medium | Low | Document dev export in error message |
| chmod change surprises anyone | None | None | Executable bit standard for scripts |

---

## Next Steps

1. User approves
2. Implement
3. Proceed to Phase 7 (Docs sync) or stop