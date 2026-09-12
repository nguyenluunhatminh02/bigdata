# Project Status — Honest Summary

Date: 2026-09-12

This document is the single source of truth for what is DONE, what is BLOCKED,
and what still needs a decision. It exists so a future session (or collaborator)
can pick up without re-deriving everything.

## Current verified numbers (2026-09-12)

- Test suite: **322 passed / 8 skipped** (56 new tests since 2026-08-29;
  coverage **48%** — the README "85%" claim was WRONG and is corrected below).
- Security regression suite (`tests/test_security.py`): **31/31** — SSRF
  allowlist, WS upgrade auth, path traversal, rate limits, input caps
  ([verified] 2026-09-12 security review pass).
- Frontend: `tsc -b` 0 errors + `vite build` clean; entry chunk 586 kB → 33.5 kB
  via `recharts` manualChunks.
- Git: 61 files modified since last commit, +1786/−651 lines (uncommitted).

## What is DONE (verified)

### Core pipeline (Phase 1-6)
- **Lambda architecture**: 7 producers → Kafka → Spark streaming → ES + S3.
- `docker-compose.yml` fixed (was unparseable: alertmanager ×3 → 1). 18 services.
  Spark images bumped 3.1.1 → 3.4.1 (compose + spark-submit packages).
- Proper packaging (`pyproject.toml`, `src.*` imports), `data/` dataset layout.
- `spark_processor.py` has `main()`, `collected_at` schema, batched NLP scoring
  via `mapInPandas` with circuit breaker + fallback chain.
- Alerting consolidated to one daemon (`src/alerting/sentiment_alert.py`)
  with webhook + Prometheus metrics + language breakdown.
- Cloud IaC: `docker-compose.cloud.yml` (9 services, Spark local mode),
  `deploy/cloud/` (bootstrap, ES migration, dual-write, TLS).
- Security contract (`docs/SECURITY-CONTRACT.md` + `docs/VERIFY-REPORT.md`, P0/P1
  verified by the deep-research workflow — 103 agents, 24/25 claims confirmed):
  - **Kafka SASL/SCRAM** auth + ACLs — applied in base `docker-compose.yml`:
    all listeners SASL_PLAINTEXT/SCRAM-SHA-512, AclAuthorizer, superuser `admin`,
    retention 168h. Bootstrap (`scripts/bootstrap_kafka_security.sh`, 2 stages:
    JAAS pre-boot + users via ZooKeeper) writes `.env.kafka` for clients.
    **Live boot test PASSED** — see "Verified end-to-end" below.
  - **Elasticsearch auth default-on** — applied: base `docker-compose.yml`
    defaults `xpack.security.enabled=true` (`${ES_AUTH:-true}`), `.env.example`
    sets `ES_AUTH=true`; prod compose requires `ELASTIC_PASSWORD`. Dev opt-out
    only via explicit `ES_AUTH=false`. App user `es_app` provisioned by
    `k8s/elasticsearch/provision-job.yaml`. ES live boot not re-run in this
    machine pass (unchanged k8s/ES config gets exercised on cluster deploy).
  - Spark `failOnDataLoss=true` (default) + startup offset validation
    (`scripts/validate_kafka_offsets.py`); Kafka retention pinned at 168h.
  - ES auth (env-driven), dashboard bearer token, Grafana creds, gitleaks in CI.
    322 tests pass (2026-09-12).

### Multi-language NLP (verified on real data)
- **Primary VN model**: `wonrax/phobert-base-vietnamese-sentiment` (pre-finetuned
  PhoBERT). Verified 6/6 on Son Tung MTP comments, incl. teencode (no-diacritic).
- Language routing: VN → PhoBERT, EN → XLM-R/VADER, non-Latin (CJK/Cyrillic/
  Arabic/Thai) → NEUTRAL (never mis-scored).
- Emoji-only comments filtered.
- **VN dataset crawled**: 20,822 raw rows (13,036 FB comments + 7,786
  e-commerce), cleaned + balanced → 6,186 rows (2062 POS/NEG/NEU) in `data/vn/`.

### Kafka SCRAM security — verified end-to-end (2026-08-29)
- Broker + ZK boot via base compose (plus local override for relaxed dev
  healthchecks), `docker compose ps` both **healthy**.
- Root cause of the P0-1 crash-loop found & fixed empirically:
  1. Preflight `cub zk-ready` injects `KAFKA_OPTS` JAAS unless
     `ZOOKEEPER_SASL_ENABLED=false` → "No JAAS configuration section named
     'Client'" FATAL → crash-loop. **Fix: `ZOOKEEPER_SASL_ENABLED: 'false'`**
     (cub reads THIS env, not broker config — verified in image source).
  2. JAAS must contain NO `Client` section (ZK is anonymous): a `Client` section
     makes the broker attempt DIGEST-MD5 against anonymous ZK → AUTH_FAILED →
     startup dies even with `zookeeper.sasl.client=false` in broker config
     (Kafka only forwards that setting to the JVM sysprop when TRUE; ZooKeeper
     defaults `"true"`). **Fix: JAAS = `KafkaServer` SCRAM only + JVM sysprop
     `-Dzookeeper.sasl.client=false` in `KAFKA_OPTS`.**
- Stage 2 (`--users`) creates `admin` + `client` SCRAM users in ZK (idempotent),
  verified via `kafka-configs --describe`.
- **Data path proven live**: SCRAM login as `admin` on BOTH listeners
  (`kafka-broker-api-versions` external + internal), topic create/describe,
  perf-test produce → offsets advance (0→5), consumer reads records back.
  (Inter-broker SCRAM confirmed: broker logs "Successfully logged in",
  inter-broker traffic rides SASL_PLAINTEXT_INTERNAL.)
- Note: console-producer single-line stdin (`<<<`) can exit before flushing —
  use perf-test/linger for reliable ad-hoc produce (not a broker defect).

### YouTube comment analysis (real end-to-end)
- `scripts/analyze_youtube.py` + `scripts/report_sentiment.py`.
- Verified: 2,000 comments of SON TUNG "COME MY WAY" →
  **45.8% POS / 9.3% NEG / 45.0% NEU**, 76% Vietnamese.
- `youtube_report.html` visual report generated.

### Dashboard security hardening (2026-09-12, [verified] via tests/test_security.py)
Independent OWASP-minded review (2 agents, 25 findings cross-checked) → all P0/P1/P2
items fixed with regression tests ([verified] labels honest):
- **SSRF guard (P0)**: chat `scrape`/`crawl` URLs now must match
  `CRAWL_ALLOWED_HOSTS` allowlist — **default empty = crawling DENIED**. Literal
  IPs, private/link-local/loopback ranges and cloud-metadata hosts (169.254.169.254,
  `metadata.google.internal`) rejected even if listed. Redirects re-validated
  per-hop (`follow_redirects=False`), so public→internal redirects are refused.
- **WS upgrade auth (P0)**: with `DASHBOARD_AUTH=on`, WebSocket upgrades are
  rejected with 401 at the HTTP layer (constant-time `secrets.compare_digest`
  token check; empty token = deny-all, fail-closed).
- **Path traversal (P0)**: static serving resolves the request path and refuses
  anything outside `frontend/dist` (`is_relative_to`), instead of letting `../`
  survive an `lstrip("/")`.
- **Input caps (P1)**: pydantic bodies `max_length=4096`, batch `max_length=1000`;
  `/api/comments?limit=` bound to 1..500 → 400; WS chat rate-limited per
  connection (5 msgs/10 s) + one global crawl slot per 60 s; WS `max_size=64 KiB`.
- **Headers (P2)**: CSP + `X-Content-Type-Options: nosniff` + `Referrer-Policy` on
  all served responses.
- **Compose defaults (P2)**: dashboard port binds `127.0.0.1:8008:8008`,
  `DASHBOARD_AUTH` defaults **on** in compose (`.env.example` keeps `off` for
  local dev), container runs as uid 1000 with `cap_drop: [ALL]`, WS host
  loopback by default (compose overrides to `0.0.0.0` inside the container net).

**Known-not-fixed (unverified/untested)**: the SPA itself cannot send the WS
`Authorization` header (auth-on breaks WS chat from the UI — REST API + WS
upgrade remain protected); GitHub Actions steps not SHA-pinned; no ingest-side
HTML escape for chat messages (XSS defense-in-depth); `.env.kafka`/key-file
perms + rotation runbook is a deploy-time task; no gitleaks step in docker.yml.

## What is BLOCKED (environment limits)

| Item | Blocked by | Workaround |
|---|---|---|
| **XLM-R fine-tune on own data** | No GPU; ~8h/epoch on CPU | Use pre-finetuned PhoBERT (active). Train later on Colab via `nlp/finetune/train_sentiment.py` |
| **ONNX export of VN model** | RAM (only 2.4GB free at attempt) | `scripts/export_vn_onnx.py` ready; run on machine with ≥8GB free. Service falls back to pipeline until then |
| **Full `docker compose up` (all 18 services)** | This host runs kafka + zookeeper only; ES/Spark/HDFS not started in this pass | Kafka+ZK security stack verified live; the rest is unchanged config verified statically (`docker compose config -q`, yaml/ps1/py all clean) |
| **Cloud deploy (AWS/Confluent)** | Needs real accounts + budget | Follow `deploy/cloud/bootstrap.md`; cloud still uses SASL/SSL + PLAIN against Confluent Cloud |

## Open decisions (still yours to make)

1. **Model license**: XLM-R (MIT) chosen as default; PhoBERT (AGPL-3.0) avoided.
   PhoBERT-VN pre-finetuned used for VN — verify license acceptable for your use.
2. **Spark form**: local-mode on a single VM (keeps <$100/mo). Accept?
3. **Cloud provider**: AWS assumed (S3 + EC2 + Confluent Cloud). Region?
4. **ES**: self-hosted on the VM (keeps budget). Accept?
5. **KRaft**: Kafka 4.0 drops ZooKeeper (KRaft-only) — scheduled as a P2 roadmap migration (cluster rebuild + replay from HDFS), out of this scope.
6. **Dashboard auth**: bearer-token gate (KISS). Accepted — compose now defaults
   it ON (`DASHBOARD_AUTH=on`); known gap: WS chat from the SPA cannot carry the
   token (see known-not-fixed above). Accept, or full SSO?
7. **Push to GitHub**: repo remote = `nguyenluunhatminh02/bigdata`. Confirm push.

## Quick start (current state)

```bash
# NLP service (multi-language, works now without ONNX)
python -m uvicorn nlp.sentiment_service:app --port 8000

# Analyze a YouTube video's comments
python scripts/analyze_youtube.py --video "VIDEO_ID" --max-comments 2000 --export r.json
python scripts/report_sentiment.py --input r.json --out report.html

# Tests
pytest tests/ -q
```
