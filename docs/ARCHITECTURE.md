# Architecture

## Overview

The Big Data Sentiment Analysis Platform implements a **Lambda Architecture** that combines batch processing for historical accuracy with stream processing for real-time insights. Data flows from multiple sources through Kafka into Apache Spark Structured Streaming, which computes sentiment using VADER and writes results to both HDFS (cold storage) and Elasticsearch (hot storage). A WebSocket-enabled dashboard provides real-time visualization, while FastAPI and alerting microservices extend the platform's capabilities.

---

## Lambda Architecture

```
                    ┌──────────────────────────────────────────────────┐
                    │              DATA PRODUCERS                      │
                    │  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐  │
                    │  │Simul.│ │Reddit│ │HN    │ │YouTube│ │News  │  │
                    │  └──┬───┘ └──┬───┘ └──┬───┘ └──┬───┘ └──┬───┘  │
                    │     └────────┴────────┴────────┴────────┘       │
                    │                    │                            │
                    └────────────────────┼────────────────────────────┘
                                         │
                                         ▼
                              ┌─────────────────────┐
                              │   KAFKA BROKER      │
                              │ social-media-topic  │
                              └──────────┬──────────┘
                                         │
                          ┌──────────────┼──────────────┐
                          │              │              │
                          ▼              ▼              ▼
              ┌──────────────────┐  ┌───────────────────────┐
              │  SPEED LAYER     │  │   BATCH LAYER (batch_ │
              │  Spark Streaming │  │   analysis.py / ml_   │
              │  (5s micro-batch)│  │   train_pipeline.py)  │
              │  VADER sentiment │  │   Parquet → HDFS → ES │
              └────────┬─────────┘  └───────────┬───────────┘
                       │                        │
                       └──────────┬─────────────┘
                                  │
                                  ▼
                    ┌─────────────────────────┐
                    │     SERVING LAYER       │
                    │  ┌──────┐  ┌─────────┐  │
                    │  │ HDFS │  │Elastic- │  │
                    │  │Parquet│  │ search  │  │
                    │  └──────┘  └────┬────┘  │
                    │                 │       │
                    └─────────────────┼───────┘
                                      │
                    ┌─────────────────┼──────────────────┐
                    │                 │                  │
                    ▼                 ▼                  ▼
              ┌──────────┐ ┌──────────────────┐ ┌──────────────┐
              │ Kibana   │ │ React Dashboard  │ │Grafana       │
              │ (Ad-hoc) │ │ (WebSocket push) │ │(Infra Metrics)│
              └──────────┘ └──────────────────┘ └──────────────┘
```

### Speed Layer

The Speed Layer processes incoming messages in near real-time with **5-second micro-batches** via Spark Structured Streaming. Each batch:

1. Reads JSON messages from Kafka topic `social-media-topic`
2. Validates and cleans the raw text (URL removal, lowercasing, special char stripping)
3. Tokenizes text and removes stopwords
4. Computes sentiment using the VADER model (via Pandas UDF)
5. Writes results to HDFS (Parquet format, cold storage) and Elasticsearch (hot storage, serving layer)

### Batch Layer

The Batch Layer runs periodically (manually or scheduled) on accumulated HDFS Parquet data:

- **`batch_analysis.py`**: Computes daily sentiment aggregates (avg score, positive/negative/neutral ratios per day) and writes insights back to Elasticsearch for historical dashboards.
- **`ml_train_pipeline.py`**: Trains a Logistic Regression + TF-IDF model on accumulated labeled data, evaluating accuracy, precision, recall, and F1 score. Saves the model to HDFS for future inference.

### Serving Layer

- **Elasticsearch** serves as the real-time query backend for the dashboard (hot storage, indexed by `comment_id`)
- **HDFS** stores raw Parquet data for batch reprocessing and model training (cold storage)
- **Kibana** provides ad-hoc exploration and visualization
- **Grafana** monitors infrastructure metrics (CPU, memory, Kafka offsets, ES health)

---

## System Components

### 1. Data Producers

All producers share a common base module (`src/producers/base_producer.py`) that provides:

- Kafka producer factory with sensible defaults (acks=all, gzip compression, retry logic)
- Logging with stdout + file handlers
- Graceful shutdown via SIGINT/SIGTERM
- Stats tracking (sent count, error rate, throughput)
- Config validation helpers

| Producer | Source | Auth | Rate | Notes |
|---|---|---|---|---|
| **simulated_producer** | Sentiment140 CSV | None | Configurable (default 2/s) | Best for demos and testing |
| **reddit_producer** | Reddit PRAW API | OAuth2 | Real-time stream | Filter by subreddit + keyword |
| **hackernews_producer** | HN Firebase API | None | Poll every 60s | Stories + comments, no auth |
| **newsapi_producer** | NewsAPI.org | API key | Poll every 60s | 100 requests/day free tier |
| **youtube_producer** | YouTube Data API v3 | API key | Poll every 30s | Search + comment threads |
| **rss_producer** | RSS/Atom feeds | None | Poll every 180s | 12+ news sources |
| **data_bot** | Multi-source | Mixed | Continuous | 15 trending keywords, 18 feeds |

### 2. Message Broker (Kafka)

- **Topic**: `social-media-topic` (auto-created)
- **Partitions**: 3 (configurable via `KAFKA_NUM_PARTITIONS`)
- **Replication**: 1 (single-broker setup)
- **Retention**: 168 hours / 1 GB per partition
- **Compression**: gzip on producer side
- **Schema**: JSON by default; Avro via Schema Registry optional

**Dead Letter Queue**: Invalid records (null comment_id, empty body, null timestamp) are routed to Kafka topic `dead-letter-queue` for later inspection.

### 3. Stream Processor (Spark Structured Streaming)

**File**: `src/processing/spark_processor.py`

Pipeline stages:

```
Kafka JSON  →  Parse  →  Validate  →  Clean text  →  Tokenize
    ↓                                                    ↓
 DLQ (invalid)                                     Remove stopwords
                                                        ↓
                                              VADER sentiment (Pandas UDF)
                                                        ↓
                                              POSITIVE / NEGATIVE / NEUTRAL
                                                        ↓
                                             ┌──────────┴──────────┐
                                             ▼                     ▼
                                         HDFS Parquet       Elasticsearch
                                         (cold storage)     (hot storage)
```

Key configuration:

| Setting | Value | Purpose |
|---|---|---|
| Trigger interval | 5 seconds | Balances latency vs throughput |
| Shuffle partitions | 20 | Parallelism for aggregation |
| Checkpoint location | HDFS | Fault tolerance and exactly-once |
| ES batch size | 1000 entries / 5 MB | Optimized bulk writes |
| ES write operation | upsert | Idempotent writes by `comment_id` |

### 4. NLP Microservice (FastAPI)

**File**: `nlp/sentiment_service.py`

Standalone REST API for text preprocessing and sentiment analysis:

- **Emoji normalization**: Maps emojis to sentiment-bearing text (e.g., `😊` → " happy ")
- **URL/mention removal**: Strips `http://...` and `@user` patterns
- **Stopword filtering**: 100+ English stopwords + domain-specific tokens
- **VADER scoring**: Compound score with POSITIVE/NEGATIVE/NEUTRAAL labels
- **Endpoints**: `/predict`, `/batch_predict`, `/health`
- **Performance**: ~500 req/sec, ~10ms latency

### 5. Dashboard Server

**File**: `src/dashboard/realtime_server.py`

Single Python server that serves both HTTP (REST + static files) and WebSocket on port 8008:

- **WebSocket push**: Polls Elasticsearch every 2 seconds and broadcasts stats + comments + anomaly alerts to all connected clients
- **REST API**: 6 endpoints for historical queries and search
- **Anomaly detection**: Z-score based on rolling 30-sample window of negative ratio; alerts on `|z| > 2.5`
- **Crawl action (WS inbound)**: The dashboard crawl bar sends `{"type":"crawl","command":"crawl AI 3 bài"}`; the server dispatches to the crawler and relays the result. Rate-limited per connection and globally capped.

### 6. Crawler (Dashboard-Triggered Ingest)

- **Crawler** (`src/crawler/`): Three modes -- keyword crawl (Google News search + scrape), single URL scrape, and RSS feed trigger. Results are sent to Kafka and pushed to dashboard via WebSocket (`crawl_update`). The crawl bar replaces the old chat interface; there is no chatbot engine.

### 7. Multi-Language NLP Service

**Files**: `nlp/preprocess.py`, `nlp/language_router.py`, `nlp/fallback.py`, `nlp/model_loader.py`, `nlp/sentiment_service.py`

- **Primary model**: ONNX-exported XLM-RoBERTa fine-tune (`nlp/models/xlmr-int8.onnx`) — **loaded only if the file exists** (it does not ship in the repo; `scripts/export_vn_onnx.py` exports it). Without it, the service runs the transformers pipeline (PhoBERT-VN for Vietnamese, XLM-R/VADER for English) + underthesea/VADER fallbacks — VN fallback is underthesea (never VN→VADER silently).
- **Language routing**: Vietnamese-diacritic heuristic (always available, offline) with an optional fastText `lid.176` path — the `fasttext` package is not installed in the image and `nlp/models/lid.176.bin` does not ship, so the heuristic is what actually runs today → sets `language` (vn/en/other) on every doc.
- **Fallback chain**: if the model is unavailable, English → VADER, Vietnamese → underthesea (never VN→VADER silently).
- **Shared cleaner**: `nlp/preprocess.py` is the canonical Unicode-safe cleaner used by BOTH Spark streaming and the FastAPI service, so scores are path-stable (keeps VN diacritics).
- **Spark integration**: `src/processing/nlp_client.py` calls the service from `mapInPandas` (batched, pooled HTTP, LRU cache, circuit breaker). Fine-tune/export scripts in `nlp/finetune/` + `scripts/export_onnx.py`.

### 8. Alerting Service

**File**: `src/alerting/sentiment_alert.py` (consolidated — was also `alerting/alert_service.py`)

Daemon that polls Elasticsearch. When the negative sentiment ratio exceeds a threshold, it:

1. Logs a prominent alert to stdout
2. Sends a webhook notification (Slack / Discord) with embed fields
3. Exposes Prometheus metrics on :9101 (negative ratio by language, alert count, check count)
4. Supports `--once` mode for tests / single-pass evaluation

### 9. Monitoring

- **Prometheus**: Scrapes metrics from Kafka JMX, Elasticsearch Exporter, cAdvisor, Node Exporter, Spark, NLP service, and the alerting service (:9101)
- **Grafana**: Pre-provisioned dashboard (`monitoring/grafana-dashboard.json`) for visualizing infrastructure health
- **Alert rules**: NLP model-unavailable, high-fallback-rate, negative-spike, ES heap, Kafka offline, low throughput (`monitoring/prometheus_alerts.yml`)

### 10. Cloud Deployment (Phase 5) — RETIRED

`docker-compose.cloud.yml` + `deploy/cloud/` were **retired 2026-09-19** (user
approved: the project deploys local docker-compose + domain, no cloud layer).
Confluent Cloud, S3, and single-VM-cloud runbooks are covered by history docs
only. Live deploy path is **docker-compose + domain** — see
[docs/DEPLOYMENT.md](DEPLOYMENT.md).

### 11. Kibana Setup

Kibana is served by the compose stack. Dashboard/visualization automation
formerly lived in `kibana-setup/` — retired 2026-09-19 with the k8s/cloud
cleanup (nothing invoked it at runtime; the stack never depended on it).

---

## Data Flow (End-to-End)

```
Producer (any source)
   │
   │  JSON message:
   │  {
   │    "comment_id": "...",
   │    "author": "user123",
   │    "body": "I love this product!",
   │    "created_utc": 1700000000.0,
   │    "subreddit": "technology"
   │  }
   ▼
Kafka topic: social-media-topic
   │
   │  Spark reads via Kafka Source (latest offsets)
   ▼
Spark Structured Streaming
   │
   │  1. Parse JSON → DataFrame
   │  2. Validate (drop nulls, empties) → DLQ for bad records
   │  3. Clean: lowercase, remove URLs/mentions/hashtags/punctuation
   │  4. Tokenize + Remove stopwords
   │  5. VADER UDF: text → compound score (-1 to 1)
   │  6. Label: >= 0.05 → POSITIVE, <= -0.05 → NEGATIVE, else NEUTRAL
   │
   ├──▶ HDFS Parquet (cold storage, append mode)
   │    Path: hdfs://namenode:9000/user/hadoop/reddit_data/
   │    Schema: comment_id, author, body, cleaned_body, filtered_words,
   │            word_cloud_text, sentiment_score, sentiment_label, timestamp
   │
   └──▶ Elasticsearch index: reddit_sentiment_index (upsert by comment_id)
         │
         ├──▶ Dashboard Server polls every 2s via ES Aggregations
         │     │
         │     └──▶ WebSocket push to browser
         │
         ├──▶ Kibana visualizations (ad-hoc analysis)
         │
         └──▶ Alerting Service polls every 60s
```

---

## Technology Choices

| Component | Choice | Rationale |
|---|---|---|
| **Message Broker** | Kafka (Confluent 7.3) | Industry standard for stream processing; high throughput, persistence, and replay capability |
| **Stream Processing** | Spark Structured Streaming | Mature, fault-tolerant, exactly-once semantics; integrates natively with Kafka and ES |
| **Sentiment Engine** | VADER | Rule-based, no training required; optimized for social media text; ~10ms per inference |
| **Hot Storage** | Elasticsearch 8.12 | Sub-second aggregation queries; full-text search; Kibana integration |
| **Cold Storage** | HDFS (Hadoop 3.2) | Cost-effective Parquet storage; native Spark read/write; batch reprocessing |
| **Dashboard** | Python (asyncio) + WebSocket | Single dependency; no Node.js required for basic mode; React frontend optional |
| **NLP Service** | FastAPI | High performance async; automatic OpenAPI docs; easy containerization |
| **Infra Monitoring** | Prometheus + Grafana | De facto standard; extensive exporter ecosystem |
| **Orchestration** | Docker Compose | Low barrier for dev/staging; production = compose + domain (k8s/Helm retired) |

---

## Scaling Considerations

### Horizontal Scaling

| Component | Strategy |
|---|---|
| **Kafka** | Add brokers, increase partitions (target: partitions >= consumers) |
| **Spark** | Add worker nodes, increase executor cores/memory, tune `spark.sql.shuffle.partitions` |
| **Elasticsearch** | Add data nodes, increase shards, use ILM for index lifecycle management |
| **Producers** | Run multiple instances with different partitions/keys |
| **Dashboard** | Add server instances behind a load balancer (each polls ES independently) |

### Performance Targets (Single Node)

| Component | Throughput | Latency |
|---|---|---|
| Kafka Producer | ~15,000 msg/sec | <10ms |
| Spark Streaming | ~10,000 msg/sec | ~500ms per micro-batch |
| FastAPI NLP | ~500 req/sec | ~10ms |
| ES Aggregation | Varies with index size | <100ms for time-range queries |
| Dashboard Poll | N/A | ~2s refresh |

### Resource Limits (Docker Compose)

| Service | Memory Limit | CPU |
|---|---|---|
| Kafka | 1 GB | Unconstrained |
| Spark Master | 2 GB | Unconstrained |
| Spark Worker | 256 MB | 2 cores |
| Elasticsearch | 2 GB | Unconstrained |
| Kibana | 1 GB | Unconstrained |
| Prometheus | 512 MB | Unconstrained |
| Grafana | 512 MB | Unconstrained |
| HDFS NameNode | 1 GB | Unconstrained |
| HDFS DataNode | 1 GB | Unconstrained |

### Production Considerations

- **Persistence**: Elasticsearch, HDFS, Kafka, Prometheus, and Grafana have named Docker volumes for data persistence
- **Networking**: All services communicate over `bigdata_net` bridge network
- **Security**: ES security disabled by default; enable `xpack.security` in production
- **Backpressure**: Spark uses `maxOffsetsPerTrigger` and Kafka consumer group rebalancing to handle backpressure
- **High Availability**: Retired k8s/Helm path; single-VM compose is the
  deploy model — HA via VM-level process supervision (compose restart
  policies) + ES/HDFS/Kafka redundancy where configured

---

## Related Documentation

- [API Reference](API.md) -- REST and WebSocket endpoints
- [Deployment Guide](DEPLOYMENT.md) -- production setup
- [Runbook](RUNBOOK.md) -- operations and troubleshooting
- [Contributing](CONTRIBUTING.md) -- development guide
