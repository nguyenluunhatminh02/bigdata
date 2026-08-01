# Phase 6: Security Hardening + CI/CD + Tests + Docs

## Context Links
- Verified: ES `xpack.security.enabled=false`; Kafka plaintext; Grafana admin/admin; dashboard no auth; `sentiment140.csv` 238MB in root; `.github/workflows/*.yml` exist but repo has no git history.
- `c:\Users\Lenovo\Desktop\bigdata\.gitleaks.toml`, `.pre-commit-config.yaml`, `SECURITY.md`, `docs\SECURITY.md`
- `c:\Users\Lenovo\Desktop\bigdata\.github\workflows\ci.yml` (ruff+mypy+pytest)

## Overview
- Date: 2026-08-01 | Priority: HIGH | Status: PLANNED
- Purpose: Close the security gaps (ES auth, Kafka SASL, Grafana creds, dashboard auth), activate CI/CD on the now-versioned repo, expand tests for multi-language + NLP fallback, and refresh docs for the cloud architecture.

## Key Insights
- Phase 1 gives us git → workflows finally run. CI must be green BEFORE Phase 5 cloud push.
- Security is layered: infrastructure auth (ES/Kafka/Grafana) + application auth (dashboard/NLP) + secret hygiene (gitleaks/pre-commit) + network (Caddy TLS, internal-only).
- Secrets: `.env` already gitignored; gitleaks + pre-commit enforce at commit time; GitHub Actions secrets for cloud keys.
- Tests: expand for Phase 2/3/4 additions (multi-lang, fallback, nlp_client, alerting webhook) — the migration safety net.

## Requirements
1. ES: enable `xpack.security.enabled=true` + TLS (or at minimum password auth for local/cloud); update ALL ES clients (spark es writer, dashboard, alerting, kibana).
2. Kafka: local dev can stay PLAINTEXT (documented); Confluent path MUST use SASL_SSL (Phase 5). Verify no plaintext creds.
3. Grafana: `GF_SECURITY_ADMIN_PASSWORD` from env; disable anonymous.
4. Dashboard: auth gate (token header / cookie) on `realtime_server.py` REST+WS; frontend login or token prompt.
5. NLP service `/predict`/`/batch_predict` behind auth (shared token) once public.
6. CI: ruff + mypy + pytest + gitleaks scan on PR; docker build job; no secrets in workflow logs.
7. Docs: README, ARCHITECTURE.md, DEPLOYMENT.md, RUNBOOK.md, SECURITY.md updated for multi-lang + cloud + auth.

## Architecture
```
[GitHub Actions] ──lint/mypy/pytest──▶ [merge to main]
     ├─ gitleaks (secrets gate)
     └─ docker build (sentiment, spark, dashboard, alerting)
[Deploy] ──docker compose.cloud──▶ [VM: ES(auth)+Spark+NLP+dashboard+Caddy(TLS)]
Secrets: .env (0600) + GitHub Secrets; gitleaks pre-commit hook.
```

## Related Code Files
### Modify
- `c:\Users\Lenovo\Desktop\bigdata\docker-compose.yml` — ES env: `xpack.security.enabled=true`, `ELASTIC_PASSWORD` from env (or `xpack.security.enabled=true` + bootstrap password); expose 9200 internal only. Kafka: document PLAINTEXT is dev-only.
- `c:\Users\Lenovo\Desktop\bigdata\monitoring\grafana-datasource.yml` — add `secureJsonData`/auth for ES if password-protected.
- `c:\Users\Lenovo\Desktop\bigdata\src\dashboard\realtime_server.py` — auth middleware: require `Authorization: Bearer <DASHBOARD_TOKEN>` (env) on REST + WS handshake; configurable off in dev.
- `c:\Users\Lenovo\Desktop\bigdata\frontend\src\**` (React) — add token/login input; attach header to WS/REST calls.
- `c:\Users\Lenovo\Desktop\bigdata\src\processing\spark_processor.py` — ES writer options `es.net.http.auth.user/pass` from env.
- `c:\Users\Lenovo\Desktop\bigdata\src\alerting\sentiment_alert.py` — ES basic-auth from env.
- `c:\Users\Lenovo\Desktop\bigdata\.github\workflows\ci.yml` — add gitleaks step; ensure pytest runs with `pip install -e .` (Phase 1 packaging).
- `c:\Users\Lenovo\Desktop\bigdata\README.md`, `docs\ARCHITECTURE.md`, `docs\DEPLOYMENT.md`, `docs\RUNBOOK.md`, `docs\SECURITY.md`, `SECURITY.md` — rewrite for new architecture + auth + cloud.

### Create
- `c:\Users\Lenovo\Desktop\bigdata\tests\test_security.py` — auth gate tests (dashboard 401 without token), ES creds present check.
- `c:\Users\Lenovo\Desktop\bigdata\tests\test_preprocessing_consistency.py` — Spark clean == FastAPI clean on mixed VN/EN corpus (Phase 3 requirement).
- `c:\Users\Lenovo\Desktop\bigdata\.env.example` — add DASHBOARD_TOKEN, ELASTIC_PASSWORD, CONFLUENT_*, AWS_* placeholders (documented, no real values).
- `c:\Users\Lenovo\Desktop\bigdata\deploy\cloud\TLS.md` — Caddy TLS (Let's Encrypt) + dashboard auth how-to.

### Delete
- None (docs overwritten in place).

## Implementation Steps
1. Enable ES auth: set `xpack.security.enabled=true`, generate passwords via `elasticsearch-setup-passwords` (or env `ELASTIC_PASSWORD`), store in `.env` (0600 on VM). Update spark es writer, dashboard ES pool, alerting, kibana (`ELASTICSEARCH_USERNAME/PASSWORD`).
2. Add dashboard auth middleware; update frontend to send token; keep dev flag `DASHBOARD_AUTH=off` default for local testing.
3. Grafana: password from `GF_SECURITY_ADMIN_PASSWORD` env; disable anonymous access.
4. Verify Kafka: local compose stays PLAINTEXT with comment; cloud compose (Phase 5) uses SASL_SSL only.
5. Add gitleaks to `ci.yml` + pre-commit; add `security.yml` workflow if not present (validate existing).
6. Write new tests (test_security, test_preprocessing_consistency, extend test_nlp_service/test_alerting/test_nlp_client).
7. Run full pytest locally; push branch → confirm CI green (lint, mypy, pytest, gitleaks, docker build).
8. Rewrite docs (README, ARCHITECTURE, DEPLOYMENT incl. cloud, RUNBOOK, SECURITY). Include cost sheet pointer to Phase 5.
9. Tag v1.0.0 release.

## Todo list
- [ ] ES auth on (xpack + TLS) + all clients updated
- [ ] Dashboard auth (REST + WS) + frontend token UI
- [ ] Grafana admin password from env; anonymous off
- [ ] Kafka SASL documented (dev PLAINTEXT / cloud SASL_SSL)
- [ ] gitleaks in CI + pre-commit; workflows validated
- [ ] New tests (security, preprocessing consistency, nlp, alerting)
- [ ] pytest green; CI green on push
- [ ] Docs rewritten (README, ARCHITECTURE, DEPLOYMENT, RUNBOOK, SECURITY)
- [ ] Release tag

## Success Criteria
- ES/Kafka/Grafana/dashboard all authenticated; no default creds anywhere.
- Dashboard returns 401 without token; WS handshake rejects unauthenticated clients.
- `gitleaks detect` clean; CI pipeline green (lint+mypy+pytest+docker build+gitleaks) on PR.
- `pytest` covers: multi-language NLP, fallback, nlp_client circuit breaker, alerting webhook, preprocessing consistency, auth gate.
- Docs reflect: multi-language pipeline, cloud architecture, cost model, security posture, runbook.

## Risk Assessment
- Enabling ES auth breaks existing clients (spark es writer, dashboard, alerting, kibana) → do in lockstep + smoke test each consumer.
- Dashboard auth could break the React WS flow → test handshake path; allow `DASHBOARD_AUTH=off` for demos.
- CI resources (Kafka/ES in CI) → current ci.yml spins containers; keep, but NLP model tests must be mocked/offline (no 270M download in CI).
- gitleaks false positives on `.env.example` placeholders → allowlist in `.gitleaks.toml` (already present).

## Security Considerations
- This phase IS the security layer: defense-in-depth (network TLS + app auth + secret hygiene).
- Rotate any keys previously leaked (memory: YouTube/NewsAPI keys already purged — verify in git history once first commit exists).
- IAM least-privilege for S3 (instance role over static keys) — document in cloud docs.
- Log redaction: never log `Authorization` headers or body text; use length counters (Phase 3).

## Next Steps
- Plan complete. Recommend running Phases in order 1→6, re-opening Phase 2 decision gate (model license) before any training spend.
