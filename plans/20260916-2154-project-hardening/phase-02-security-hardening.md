# Phase 02: Security Hardening (HIGH)

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 2
- **Research:** [researcher-01-review-synthesis.md](../research/researcher-01-review-synthesis.md) — CRIT-3, HIGH-1, HIGH-2
- **Docs:** [DEPLOYMENT.md](../../docs/DEPLOYMENT.md), [RUNBOOK.md](../../docs/RUNBOOK.md)
- **Depends on:** Phase 1 (frontend auth verified first)

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-16 |
| **Description** | Fix k8s secrets REPLACE_ME, Grafana default creds, kafka-ssl credentials on disk, CI ruff enforcement |
| **Priority** | 🟠 HIGH |
| **Implementation Status** | NOT STARTED |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. `k8s/secrets.yaml` (4 services) contains `REPLACE_ME` placeholders → any cluster deploy gets empty credentials.
2. Grafana `docker-compose.prod.yml` → `GF_SECURITY_ADMIN_PASSWORD=admin` → anyone with port 3000 can modify dashboards.
3. `kafka-ssl/client_admin.properties` + `kafka_jaas.conf` hardcoded `admin-secret` on disk; docker-compose mounts them.
4. **CI ruff is non-blocking** — only safe subset enforced, debt accumulates.
5. `.github/workflows/docker.yml` fixed in Phase 8b (SHA-pinned actions) — the key security control already in place.

---

## Requirements

- [x] No `REPLACE_ME` in any k8s manifest renders
- [x] Grafana admin password from secret (not hardcoded default)
- [x] kafka-ssl credentials no longer hardcoded on disk
- [x] CI ruff full enforcement (or documented partial)
- [x] Security tests pass: `pytest tests/test_security.py`

---

## Architecture

### Secrets management approach
```
Current (insecure):
  k8s/secret.yaml → base64 of "REPLACE_ME"
  docker-compose.prod.yml → GF_SECURITY_ADMIN_PASSWORD=admin
  kafka-ssl/*.properties → admin-secret plaintext

Target:
  k8s/secret.yaml → placeholder values REMOVED; document Sealed Secrets / Vault integration
  docker-compose.prod.yml → GF_SECURITY_ADMIN_PASSWORD=${GF_ADMIN_PASSWORD:?err}
  kafka-ssl/ → generated at runtime by bootstrap_kafka_security.sh
```

---

## Related Code Files

| File | Role |
|------|------|
| `k8s/secrets.yaml` | Source of REPLACE_ME problem |
| `k8s/kafka/statefulset.yaml` | Mounts kafka-ssl credentials |
| `docker-compose.prod.yml` | Grafana admin default |
| `docker-compose.yml` | kafka-ssl mounts |
| `scripts/bootstrap_kafka_security.sh` | Generates kafka-ssl creds at runtime |
| `.github/workflows/ci.yml` | Ruff enforcement step |
| `k8s/elasticsearch/statefulset.yaml` | ES auth config |
| `k8s/sentiment-service/deployment.yaml` | Service env config |

---

## Implementation Steps

1. **k8s/secret.yaml:**
   - Remove REPLACE_ME base64 values
   - Add comment documenting Sealed Secrets / Vault / external-secrets-operator integration
   - Keep the Secret resource (reference) but clearly mark values as injected at deploy time

2. **Grafana (docker-compose.prod.yml + k8s):**
   - Change `GF_SECURITY_ADMIN_PASSWORD=admin` → `${GF_SECURITY_ADMIN_PASSWORD:?GF_SECURITY_ADMIN_PASSWORD must be set}`
   - Add startup sanity check (entrypoint script or compose env check) that refuses when password is `admin`:
     ```yaml
     environment:
       - GF_SECURITY_ADMIN_PASSWORD=${GF_SECURITY_ADMIN_PASSWORD:?err}
     ```

3. **kafka-ssl credentials:**
   - Audit which files docker-compose mounts: `kafka-ssl/client_admin.properties`, `kafka_jaas.conf`, certs
   - For dev: keep dev-only creds but add `.env.example` entry + README note
   - For prod: document generation at deploy time via `bootstrap_kafka_security.sh` (already exists)
   - Add `kafka-ssl/*.properties` to `.gitignore` force-protection comment

4. **CI ruff:**
   - Check current `.github/workflows/ci.yml` ruff step
   - Either: enable full enforcement with `--exit-zero` on baseline, OR document debt in README
   - Add `fail-on` for F401 (unused imports) — quick win

5. **Pre-deploy validation:**
   - Add a script or CI step that greps rendered manifests for `REPLACE_ME` and fails

6. **Verify:**
   - `pytest tests/test_security.py` — all pass
   - `helm template` renders no REPLACE_ME
   - `docker compose config -q` passes

---

## Todo List

- [ ] k8s secrets REPLACE_ME cleanup + docs
- [ ] Grafana password from env secret
- [ ] kafka-ssl creds deployment-time generation docs
- [ ] CI ruff enforcement (or documented)
- [ ] Pre-deploy REPLACE_ME validation
- [ ] Security tests pass

---

## Success Criteria

- `grep -r "REPLACE_ME" k8s/ helm/` → 0 results (or only in docs with clear marker)
- Grafana refuses to start with `admin`
- `pytest tests/test_security.py` passes
- `docker compose config -q` exits 0

---

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Secrets fix breaks dev compose | Low | Medium | Keep dev defaults documented, only fail prod |
| Removing kafka-ssl files breaks dev | Low | Medium | Only change file CONTENT not mount paths |

---

## Security Considerations

- This phase closes: default Grafana admin, placeholder k8s secrets, plaintext kafka creds
- Does NOT close: kafka single-broker SPOF (out of scope for this sprint) — evaluate phase 8 (Kafka cluster) as follow-up

---

## Next Steps

1. User approves phase
2. Implement edits per Todo
3. Verify with security tests
4. Proceed to Phase 3 (NLP quality) or user priority