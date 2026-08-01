# Phase 5: Cloud Migration within $100/month

## Context Links
- `research\researcher-02-cloud-architecture.md` (cost model, migration steps)
- `docker-compose.yml` (current self-hosted stack: ZK/Kafka/HDFS/Spark/ES/...)
- User decisions: keep Spark in streaming path; < $100/mo; 1-10K msg/min.

## Overview
- Date: 2026-08-01 | Priority: HIGH | Status: PLANNED
- Purpose: Run the production pipeline on managed Kafka (Confluent Cloud Basic) + S3 cold storage + a single small VM for the compute stack (Spark LOCAL mode + self-hosted ES + NLP + dashboard). **Budget is the hard constraint**: total monthly target ≤ $100.

## Key Insights (honest trade-offs)
- **Spark stays** (user requirement) but runs in **LOCAL mode on one small VM** (~t3.medium/large), NOT a managed cluster — EMR/MSK would blow the budget ($250+/mo). This preserves the Lambda architecture for academic/demo value at near-zero incremental cost.
- **Confluent Cloud Basic** is the only affordable "managed" piece: first eCKU free, ~$20-80/mo realistic. Zero producer code change (Kafka protocol + SASL/SSL).
- **Elasticsearch: self-hosted on the same VM** (single-node, 2-4GB heap). Elastic Cloud hot tier ($150-400/mo) breaks budget. Accept single-node ES risk (RF=1 already today).
- **S3 for cold Parquet** with lifecycle → Glacier Instant (~$5-10/mo). Replaces HDFS (drop namenode/datanode).
- **Dashboard + NLP + monitoring** on the same VM behind a reverse proxy (Caddy/Traefik) — avoid Fargate/ALB ($60+/mo). Grafana Cloud free tier for remote dashboards, or self-hosted Grafana on VM.
- Daily volume ~5-10GB Parquet → S3 Standard→Glacier Instant lifecycle keeps it cheap.

## Cost model (target ≤ $100/mo)
| Item | Est. |
|---|---|
| Confluent Cloud Basic (1 eCKU free + usage) | $20-80 |
| VM t3.medium (2vCPU/4GB) on-demand | ~$30 |
| Self-hosted ES on same VM | $0 (included) |
| Spark local mode on same VM | $0 (included) |
| S3 + Glacier Instant (5-10GB/day) | ~$5-10 |
| Grafana Cloud free tier | $0 |
| **Total** | **~$55-120** (target: keep Confluent low) |

> If Confluent usage pushes over, drop to self-hosted Kafka on the VM (KRaft mode, ~$0) — trade-off documented; default is managed.

## Architecture (target)
```
[7 producers] ──SASL/SSL──▶ [Confluent Cloud Basic] (managed Kafka)
                                  │
                     ┌────────────┴─────────────┐
                     ▼                          ▼
        [VM: Spark LOCAL streaming]       [DLQ → Confluent]
        NLP client ──HTTP──▶ [NLP FastAPI (ONNX XLM-R)]
        write ▼
   ┌─────────────────────────────────┐
   │ S3 (Parquet cold)   ES 8.12 self-hosted (hot) │
   └─────────────────────────────────┘
   [Dashboard React + WS]  [Kibana]  [Prometheus/Grafana + Alertmanager]
        all on same VM behind Caddy
```
- Remove from compose: zookeeper, kafka, schema-registry, namenode, datanode.
- Add: Confluent env (bootstrap+keys), S3 write from Spark (hadoop-aws or boto via forEachBatch), Caddy reverse proxy.
- ES snapshot/restore from old cluster to new VM (scripts/es_backup.sh exists).

## Related Code Files
### Modify
- `c:\Users\Lenovo\Desktop\bigdata\src\producers\base_producer.py` — add SASL/SSL config from env (`KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, `KAFKA_SASL_USERNAME`, `KAFKA_SASL_PASSWORD`) → passed to `KafkaProducer`.
- `c:\Users\Lenovo\Desktop\bigdata\src\processing\spark_processor.py` — configurable output: `HDFS_PATH` env stays but add `S3_PATH` (s3a://) + hadoop-aws jar + env creds; add `kafka.security.protocol` etc. for spark-sql-kafka.
- `c:\Users\Lenovo\Desktop\bigdata\docker-compose.yml` → add `docker-compose.cloud.yml` (below) OR env-driven profiles; keep local compose working (dev).
- `c:\Users\Lenovo\Desktop\bigdata\.env.example` — add cloud vars (CONFLUENT_*, AWS_*).

### Create
- `c:\Users\Lenovo\Desktop\bigdata\docker-compose.cloud.yml` — cloud-only compose: spark-submit (local mode `local[2]`), elasticsearch (single-node, auth in Phase 6), sentiment-service, dashboard, alerting, prometheus+alertmanager+grafana, caddy. No Kafka/HDFS/ZK.
- `c:\Users\Lenovo\Desktop\bigdata\deploy\cloud\bootstrap.md` — step-by-step: create Confluent cluster/topics/API key, create VM (t3.medium, EBS 100GB gp3), install docker, git clone, `cp .env.example .env`, fill secrets, `docker compose -f docker-compose.cloud.yml up -d`.
- `c:\Users\Lenovo\Desktop\bigdata\deploy\cloud\es_migration.md` — snapshot local ES → S3 → restore on VM ES (or reindex from Parquet). Use `scripts/es_backup.sh` as base.
- `c:\Users\Lenovo\Desktop\bigdata\deploy\cloud\dual_write.md` — migration plan: run producers against BOTH old and Confluent for a window; verify counts; cut over.
- `c:\Users\Lenovo\Desktop\bigdata\deploy\cloud\Caddyfile` — reverse proxy: dashboard :8008→React, :8000 NLP internal, Kibana.

### Delete
- Nothing deleted (local compose retained for dev); old HDFS volumes ignored in cloud compose.

## Implementation Steps
1. Sign up Confluent Cloud Basic; create environment + cluster + 3 topics (`social-media-topic`, `dead-letter-queue`, internal); create API key.
2. Add SASL/SSL to `base_producer.make_producer`; test one producer against Confluent locally.
3. Create VM (t3.medium) + EBS; install docker + compose plugin; open security group (SSH, 80/443, 9093, internal only).
4. Author `docker-compose.cloud.yml` (single-node everything; Spark local mode `local[2]`; ES 2-4GB heap; NLP + dashboard + monitoring + Caddy).
5. S3: create bucket + lifecycle (Standard 30d → Glacier Instant); add `hadoop-aws` jar to spark-submit packages; `S3_PATH=s3a://bucket/sentiment/`.
6. ES migration: snapshot/restore per `deploy/cloud/es_migration.md` (or reindex from Parquet via `batch_analysis.py`-style job).
7. Dual-write window: producers → old Kafka (dev) + Confluent; compare offsets; cut over, retire old stack.
8. Verify dashboards/alerts via Grafana Cloud or self-hosted Grafana; set budget alerts in Confluent console (e.g. $40 threshold).
9. Document costs; add `deploy/cloud/bootstrap.md`.

## Todo list
- [ ] Confluent cluster + topics + API key
- [ ] SASL/SSL in `base_producer.make_producer` + tested
- [ ] `docker-compose.cloud.yml` (Spark local + ES + NLP + dashboard + Caddy)
- [ ] VM provisioned; docker ready
- [ ] S3 bucket + lifecycle + `hadoop-aws` in spark-submit
- [ ] ES snapshot/restore to VM
- [ ] Dual-write + cutover
- [ ] Grafana/Alertmanager working in cloud; Confluent budget alert set
- [ ] `deploy/cloud/bootstrap.md` written

## Success Criteria
- Full pipeline runs on cloud; VN+EN sentiment flows Kafka→Spark→S3+ES→dashboard.
- Total monthly bill ≤ $100 (validated by cloud cost dashboard after 1 week).
- Producers use SASL/SSL; dashboard reachable via Caddy over HTTPS.
- Migration zero-downtime (dual-write verified; old stack retired cleanly).

## Risk Assessment
- Confluent cost creep (egress) → budget alert + `replication.factor` awareness; fallback self-hosted KRaft Kafka.
- Single-node ES on t3.medium → acceptable for demo scale; snapshot daily to S3.
- Spark local on shared VM contends with ES/NLP → cap heap (ES 2g, Spark driver 1g, executors local) and verify at 10K msg/min.
- VM t3.medium (4GB) too small? → upgrade to t3.large (~$55/mo) still within budget; monitor RSS (Phase 1 has RSS helper).
- hadoop-aws jar version mismatch with Spark 3.1.1 → pin `hadoop-aws:3.2.0` matching Hadoop 3.2.

## Security Considerations
- Confluent API key stored in `.env` (gitignored) + on VM with 0600 perms.
- ES self-hosted: enable `xpack.security` in Phase 6; internal-only network until then.
- S3 credentials: use instance role (IAM) not keys if possible; else env keys with restricted policy.
- Caddy handles TLS; no auth yet (Phase 6 adds dashboard/NLP auth).
- No secrets in compose files; all via env.

## Next Steps
- Phase 6: security hardening, CI/CD, tests, docs.
