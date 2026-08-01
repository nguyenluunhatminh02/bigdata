# Plan: Production Upgrade — Multi-Language Cloud Pipeline

Date: 2026-08-01 | Planner: subagent (planning) | Status: PLANNED — not implemented

## Goal
Upgrade the real-time sentiment big-data platform for production: fix blocking bugs so the
stack boots, add Vietnamese+English sentiment (PhoBERT/XLM-R via ONNX batch endpoint), keep
Spark in the streaming path (Lambda architecture, academic value), and migrate to cloud under
a hard $100/month budget.

## Hard constraints (from user)
1. Keep Spark Structured Streaming in the pipeline (academic/demo value).
2. Multi-language: Vietnamese + English.
3. Scale target: 1-10K msg/min (~17-170 msg/s).
4. Cloud + managed services, but budget < $100/month.
5. Preserve Lambda architecture (speed layer + batch layer).

## Honest budget reality (drives Phase 5 shape)
- Managed Spark (EMR/MSK cluster) → $250+/mo → REJECTED.
- Elastic Cloud hot storage → $150-400/mo → REJECTED; self-host ES 8.12 on a single VM.
- Confluent Cloud Basic: first eCKU free → ~$20-80/mo → ACCEPTED (only affordable "managed" piece).
- Single small VM (t3.large-class, Spark LOCAL mode + self-hosted ES + NLP + dashboard):
  ~$30-45/mo → ACCEPTED.
- S3 Glacier Instant cold storage: ~$5-10/mo → ACCEPTED.
- Grafana Cloud free tier / self-hosted Prometheus on VM: ~$0-15/mo.
- **Result: "managed" applies to Kafka + S3; the compute stack self-hosts on ONE VM.**
  Spark stays, but in LOCAL mode on that VM — not a cluster. This is the only shape that
  satisfies both "keep Spark" and "<$100". Tension vs researcher-02's "drop Spark" is noted
  in Phase 5.

## Verified critical bugs (must fix in Phase 1)
1. `docker-compose.yml` defines `alertmanager` 3x (lines 448, 534, 596) → `docker compose config` fails, stack cannot start.
2. Not a git repo; `.github/workflows/`, `.gitleaks.toml`, `.pre-commit-config.yaml` exist but CI never runs.
3. Security all disabled (ES xpack, Kafka plaintext, Grafana admin/admin, no dashboard auth).
4. NLP is English-only (VADER); RSS producers ingest 14 Vietnamese feeds → VN scored ~0.
5. Duplicate alerting (alerting/alert_service.py + src/alerting/sentiment_alert.py).
6. Spark vs FastAPI preprocessing inconsistent (regex stripping Vietnamese chars).
7. Producers `from base_producer import ...` — CWD-dependent, not a package.
8. `spark_processor.py` runs at module level (no `main()`).
9. Schema drift: `build_record` adds `collected_at`; Spark schema drops it.
10. ES index mapping created dynamically/manually; 238MB `sentiment140.csv` in repo root; RF=1.

## Research links
- `research\researcher-01-nlp-multilang.md` (PhoBERT vs XLM-R, ONNX, dynamic batching)
- `research\researcher-02-cloud-architecture.md` (Confluent, Elastic Cloud, S3, cost model)
- `research\researcher-03-reference-repos.md` (2 external repos: trained-model-in-streaming + ML feature-eng matrix → inform Phase 2/3)

## Phases
| # | Phase | Status | File |
|---|-------|--------|------|
| 1 | Fix critical bugs + local stack boots | PLANNED | phase-01-fix-critical-bugs-and-local-stack.md |
| 2 | Multi-language NLP service (ONNX + dynamic batching + routing + ML baseline) | PLANNED | phase-02-multilang-nlp-service.md |
| 3 | Spark ↔ NLP integration + preprocessing alignment + fallback chain | PLANNED | phase-03-spark-nlp-integration.md |
| 4 | Consolidate alerting + observability | PLANNED | phase-04-alerting-and-observability.md |
| 5 | Cloud migration within $100/mo (Confluent + single VM + S3) | PLANNED | phase-05-cloud-migration-under-100.md |
| 6 | Security hardening + CI/CD + tests + docs | PLANNED | phase-06-security-cicd-tests-docs.md |

## Execution order & dependencies
1 → 2 → 3 → 4 → 5 → 6. Phase 1 unblocks everything (compose won't even parse today).
Phases 2-3 are the feature core (multi-language). Phase 5 is independent-ish but assumes
1-3 stable; Phase 6 wraps security + CI + docs around the whole.

## Definition of done (whole plan)
- `docker compose config -q` passes and `docker compose up -d` boots cleanly.
- Vietnamese text gets meaningful sentiment (XLM-R fine-tune, NOT VADER).
- Pipeline on cloud runs at 1-10K msg/min for < $100/mo total.
- No known secrets in git; CI green; ES/Kafka/Grafana/dashboard authenticated.
- Single alerting service; consistent preprocessing between Spark and FastAPI.

## Unresolved questions for the user (blockers at decision gates)
1. Model license: XLM-R (MIT, no word-seg needed) recommended over PhoBERT (AGPL-3.0 risk). Approve?
2. Spark local-mode on a shared VM acceptable, or is a managed Spark cluster mandatory (breaks budget)?
3. Cloud provider: AWS assumed (S3 + EC2 + Confluent). Confirm region.
4. ES: self-hosted on the VM (accepted) vs Elastic Cloud (breaks budget unless tiny retention).
5. Dashboard auth: token-header gate (KISS) acceptable, or full SSO required?
