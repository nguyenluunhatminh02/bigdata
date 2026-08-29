# Project Status — Honest Summary

Date: 2026-08-29

This document is the single source of truth for what is DONE, what is BLOCKED,
and what still needs a decision. It exists so a future session (or collaborator)
can pick up without re-deriving everything.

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
    247+ tests pass.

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
6. **Dashboard auth**: bearer-token gate (KISS). Accept, or full SSO?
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
