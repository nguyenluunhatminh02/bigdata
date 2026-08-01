# Researcher-02: Cloud-managed Big Data Architecture Migration

Date: 2026-08-01
Scope: Kafka→Spark→ES sentiment pipeline → cloud managed, 1-10K msg/min.
Note: WebSearch returned no results in env (regional restriction). Relied on 1 successful WebFetch (Confluent pricing) + established provider knowledge. Pricing ballpark — confirm on provider pages.

## Executive summary
At 1-10K msg/min this pipeline is tiny. **Biggest finding: Spark structured streaming is the WRONG tool at this scale — remove from streaming path, keep only for scheduled batch ML training.** Everything else ports with near-zero code change if right managed services chosen. **Recommend AWS as primary cloud** (best fit for Kafka-protocol + Parquet + Spark constraints), with Confluent Cloud + Elastic Cloud as multi-cloud managed layers.

## 1. Managed Kafka — Confluent Cloud (Basic/serverless)
| Option | Kafka-protocol | Cost @1-10K msg/min | Ops |
|---|---|---|---|
| **Confluent Cloud Basic** | Yes (kafka-python, spark-sql-kafka via SASL/SSL) | First eCKU free, then $0.14/eCKU-hr + egress + storage → realistically **$20-80/mo** | Zero, serverless |
| AWS MSK | Yes | 3-broker min ≈ **$230-260/mo** + EBS | Managed but tune brokers |
| Redpanda Cloud | Yes | lower per-unit | smaller ecosystem |
| Azure Event Hubs | Yes (compat layer) | $20-40/mo | Kafka support is compatibility layer |
| GCP Pub/Sub | **No** | — | Rejected: breaks kafka-python + spark-sql-kafka |

Why Confluent: at this throughput ~0.1% of Basic tier's 250MBps cap → near-free first eCKU band. Full Kafka protocol = zero producer changes. Managed S3-sink connector (Parquet) can replace custom Parquet writer. MSK only if single-vendor AWS bill + ~$250/mo floor acceptable.

## 2. Managed Elasticsearch — Elastic Cloud
- **Elastic Cloud**: true ES 8.x, API/client compatible with 8.12 code. Managed snapshots/upgrades/health. **~$150-400/mo** for ~100-300GB hot (30-day retention).
- AWS OpenSearch Service: fork, not API-identical. ILM/kNN/some APIs differ; requires reindex. Cheaper list price, but porting + reindex effort.
- Self-hosted ES on EKS: defeats purpose (ES is most ops-heavy component).
- **Why Elastic Cloud:** keeps search semantics + dashboards intact, no reindex to different engine, avoids painful 8.12→OpenSearch migration. Second lock-in point (after Confluent) — document snapshot/restore exit path.

## 3. Spark — honest recommendation: REMOVE from streaming, keep serverless for batch
1-10K msg/min ≈ 170-1,700 events/sec. Spark at this scale burns cluster idling >90% + micro-batch latency (5-30s) you don't need. **Replace streaming job with single Python worker** (confluent-kafka consumer + VADER singleton + pyarrow/Connect sink → ES + S3). VADER pure Python → pandas-UDF logic ports trivially.
Keep managed Spark ONLY if batch ML training needs it → **AWS EMR Serverless** (or Dataproc Serverless), pay-per-job ~$10-40/mo. At GBs/day honestly evaluate Polars/pySpark-on-notebook vs Spark entirely.

## 4. Cold storage — S3
- S3 Standard ~$0.023/GB-mo; Glacier Instant Retrieval ~$0.004/GB-mo. GCS ~tie but GCP disfavored (Pub/Sub not Kafka-compatible). ADLS Gen2 2x S3 — skip.
- At ~5-10 GB/day Parquet (~1.8-3.6 TB/yr) → **~$10-60/mo** Standard or **~$5-25/mo** Glacier Instant. Lifecycle rules age hot→Glacier Instant.

## 5. Dashboard + FastAPI
- React SPA: **CloudFront + S3** (~$5-15/mo).
- FastAPI: **ECS Fargate** behind **ALB** — ALB natively supports WebSockets (dashboard live polling/WS) ~$30-60/mo.
- Prometheus/Grafana: **Grafana Cloud free tier** enough; or Amazon Managed Prometheus ~$10/mo.

## 6. Target architecture (text)
```
[Social/feed ingest] --kafka-python--> [Confluent Cloud Basic]  (serverless ~$0-80/mo)
                                            | SASL/SSL
        [FastAPI worker: Fargate]   [S3-sink Connector / pyarrow]
        VADER + write                |
        |----> [Elastic Cloud] <-----+   (hot: dashboard queries ~$150-400/mo)
        |            ^ WebSocket
[S3 Parquet cold]  [React SPA: CloudFront+S3]  (~$5-15/mo)
[EMR Serverless] (batch ML training, on-demand ~$10-40/mo)
[Grafana Cloud / AMP]  (~$0-20/mo)
```

## 7. Migration steps (high-level)
1. Confluent Cloud Basic cluster + topics; producers SASL/SSL (bootstrap change only, no code change).
2. Dual-write briefly (or MirrorMaker 2) self-hosted → Confluent; validate no data loss.
3. Deploy Python streaming worker to Fargate (VADER + ES + S3 Parquet). Turn off Spark streaming.
4. Migrate ES: snapshot self-hosted ES 8.12 → S3 → restore into Elastic Cloud (or live reindex.remote). Flip dashboard/API ES client config.
5. React → CloudFront+S3; FastAPI → Fargate behind ALB.
6. Batch training → EMR Serverless (Spark 3.5/4.x; pandas UDF API stable).
7. Cut over, retire Docker Compose + HDFS, parallel run 1-2 weeks.

## 8. Risks
- **ES migration** only risky one: snapshot/restore or remote reindex, plan downtime or blue/green. (Elastic Cloud avoids worse OpenSearch fork-reindex.)
- **Kafka config drift**: Confluent Basic caps 1,500 partitions (plenty) + SASL/SSL auth — confirm spark-sql-kafka/kafka-python configs before cutover. Schema Registry optional on Basic.
- **Worker reliability**: single Python worker must handle consumer-group offsets, retries, backpressure (at-least-once acceptable for sentiment dashboards; note it).
- **Egress costs**: keep compute in one AWS region; peer Fargate↔Confluent via PrivateLink/VPC.
- **Lock-in**: Confluent + Elastic are two lock-in points; exit paths cheap (same Kafka protocol → MSK; snapshot → self-hosted ES).
- **VADER port**: already isolated singleton — ports as-is; keep test suite (27+10 tests) as migration safety net.

## 9. Cost estimate (ballpark, AWS + Confluent + Elastic)
| Item | /month |
|---|---|
| Confluent Cloud Basic | $20-80 |
| Elastic Cloud (hot 100-300GB) | $150-400 |
| Fargate (worker + FastAPI + ALB) | $60-120 |
| CloudFront + S3 dashboard | $5-15 |
| S3 cold Parquet (Glacier Instant) | $5-25 |
| EMR Serverless (training, if kept) | $10-40 |
| Grafana/AMP | $0-20 |
| **TOTAL** | **~$250-700** |

Self-hosted stack real cost = VPS/VM compute + HDFS disks + ES node + ops time; typically wash or cheaper once engineering time counted, and removes ZK/Spark/ES/HDFS maintenance.

## 10. Unresolved questions
- Exact daily GB volume + hot-retention length (biggest Elastic Cloud cost driver — 7 vs 30 days roughly halves/quads it).
- Is Spark still needed for batch training, how many job-hours/month?
- Region/data-residency requirements.
- Dashboard latency requirement: Python worker + ES path ~1-10s E2E; Spark gave 5-30s. Sub-second needs in-memory layer — not justified at this scale.
- Exactly-once semantics required, or at-least-once fine for sentiment dashboard?

## Sources
- Confluent pricing (verified via fetch): Basic, $0.14/eCKU-hr, first eCKU free, 250/750MBps, 1,500-partition cap
- AWS MSK / OpenSearch / EMR Serverless / S3 pricing pages
- Elastic Cloud pricing
- GCS / Azure Storage pricing
- Azure Event Hubs Kafka overview
- GCP Pub/Sub (no Kafka protocol)
- Elasticsearch reindex-from-remote docs
- Confluent Cloud docs (kafka client + spark compat)
