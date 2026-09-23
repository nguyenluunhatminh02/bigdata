# Big Data Sentiment Analysis Platform

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![Spark 3.3.0](https://img.shields.io/badge/Spark-3.3.0-orange)](https://spark.apache.org/)
[![Kafka 7.3](https://img.shields.io/badge/Kafka-7.3-black)](https://kafka.apache.org/)
[![Elasticsearch 8.12](https://img.shields.io/badge/ES-8.12-success)](https://www.elastic.co/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED)](https://www.docker.com/)
[![Multi-lang](https://img.shields.io/badge/NLP-Vietnamese%20%2B%20English-blueviolet)]()
[![Deploy](https://img.shields.io/badge/Deploy-Compose%20%2B%20Domain-blue)]()
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![CI](https://img.shields.io/badge/CI-passing-brightgreen)]()
[![codecov](https://img.shields.io/badge/coverage-83%25-brightgreen)]()

Real-time **multi-language** sentiment analysis platform using Lambda Architecture with large-scale data stream processing, low latency, and high reliability.

**Key capabilities**: Stream 1.6M+ tweets per dataset, process 10K msg/sec with Spark, visualize in real-time via WebSocket-pushed dashboard, detect sentiment anomalies automatically, and alert on negative spikes. **Vietnamese + English** sentiment via PhoBERT-VN + XLM-R (ONNX optional) with VADER/underthesea fallback; deploys on a **single VM with docker-compose + domain** (k8s/Helm/cloud layers retired).

---

## Architecture

```mermaid
graph TD
    DS[(Data Sources)] --> |Producers| K[Kafka Broker]

    subgraph Speed Layer
    K --> S[Spark Structured Streaming]
    S --> |VADER Sentiment| S
    S --> DLQ[(Dead Letter Queue)]
    end

    subgraph Storage
    S --> |Parquet| HDFS[(HDFS Cold)]
    S --> |Upsert| ES[(Elasticsearch Hot)]
    end

    subgraph Serving
    ES --> D[React Dashboard]
    D --> WS[WebSocket Push]
    D --> API[REST API]
    ES --> KI[Kibana]
    end

    subgraph Microservices
    NLP[FastAPI NLP Service]
    ALT[Alerting Service]
    CRAWL[Web Crawler — crawl bar action]
    end

    subgraph Monitoring
    PROM[Prometheus] --> GRAF[Grafana]
    end

    HDFS --> BA[Batch Analysis]
    HDFS --> ML[ML Training]
```

---

## Features

1. **Lambda Architecture** -- Speed layer (Spark Streaming, 5s micro-batches) + Batch layer (daily aggregates, ML model training)
2. **Multiple Data Sources** -- Sentiment140 simulator, Reddit (PRAW), YouTube, NewsAPI, HackerNews, RSS feeds, universal Data Bot
3. **Real-time Dashboard** -- WebSocket-pushed updates at 2s intervals, zero polling in browser
4. **Anomaly Detection** -- Z-score based rolling window detects sentiment spikes automatically
5. **NLP Microservice** -- Standalone FastAPI with emoji normalization, stopword removal, VADER scoring
6. **Chart-First Live Dashboard** -- KPI hero + trend/distribution/score/source charts, anomaly ticker, live comment wall
7. **Web Crawler (crawl bar)** -- On-demand crawling (Google News, RSS, single URL) triggered from the dashboard crawl bar
8. **Automated Alerting** -- Webhook notifications (Slack/Discord/Telegram) on threshold breaches
9. **Dead Letter Queue** -- Invalid records routed to separate Kafka topic for inspection
10. **Avro Support** -- Optional Schema Registry integration for structured message serialization
11. **Full Monitoring** -- Prometheus + Grafana for infrastructure metrics
12. **Kibana Integration** -- Pre-built dashboards (donut, timeline, word cloud, metric cards)
13. **1-Click Pipeline** -- `run_pipeline.ps1` starts everything from infrastructure to dashboard

---

## Quick Start

```bash
# Prerequisites: Python 3.10+, Docker, 8 GB+ RAM
# Download sentiment140.csv from Kaggle and place in data/

# 1. Start infrastructure (bootstrap writes Kafka JAAS — required BEFORE first up)
#    Verified end-to-end 2026-08-29: kafka/zookeeper healthy + SCRAM login on
#    both listeners (see docs/STATUS.md "Kafka SCRAM security").
./scripts/bootstrap_kafka_security.sh   # first run only: writes kafka-ssl/ + .env.kafka
#   Dev hosts use the documented dev-only creds by default. For prod-like envs
#   (CI/cloud) export ADMIN_PASS + CLIENT_PASS first — the script fails hard
#   otherwise. BACKUP_DIR env-var configures the ES snapshot dir in es_backup.sh.
docker compose up -d
# then create the SCRAM users once the broker is up:
./scripts/bootstrap_kafka_security.sh --users

# 2. Run the full pipeline (auto)
.\run_pipeline.ps1

# 3. Open dashboard
# http://localhost:8090   (Caddy reverse proxy: /api/analyze -> analyzer,
#                          mọi thứ khác -> dashboard :8008; spark-master owns 8080)
```

**Full guide**: [QUICKSTART.md](QUICKSTART.md)

---

## Documentation

| Document | Description |
|---|---|
| [QUICKSTART.md](QUICKSTART.md) | 10-minute setup guide with step-by-step instructions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Lambda architecture, data flow, component design |
| [docs/API.md](docs/API.md) | REST API, WebSocket protocol, NLP service endpoints |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Docker Compose (local + domain), production considerations |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Operations, troubleshooting, recovery procedures |
| [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) | Development setup, coding standards, PR workflow |

---

## Security

Security and data-truth decisions are pinned in two authoritative documents:

- **[docs/SECURITY-CONTRACT.md](docs/SECURITY-CONTRACT.md)** — binding contract for the security/data-truth layer: Kafka **SASL/SCRAM** auth + ACLs (no unauthenticated PLAINTEXT listeners), Elasticsearch auth **default-on** (opt out only via explicit `ES_AUTH=false`), Spark `failOnDataLoss=true` + startup offset validation, Kafka retention pinned at 168h.
- **[docs/VERIFY-REPORT.md](docs/VERIFY-REPORT.md)** — deep-research verification report behind the contract (103 agents, 24/25 claims confirmed against code/config).

Stack: **Spark 3.3.0**, **Elasticsearch 8.12**, Kafka (Confluent 7.3) authenticated via SASL/SCRAM.

---

## Service Ports

| Service | Dev port (docker-compose.yml) | Boot port (docker-compose.boot.yml) | URL |
|---|---|---|---|
| **Dashboard (HTTP + WebSocket)** | 8008 | 8008 (+ 8009 TLS) | **http://localhost:8090** (qua Caddy) |
| **Public (Cloudflare Tunnel)** | — | — | **https://sentiment.caphesuachua.blog** |
| FastAPI NLP Service | 8000 | **8002** | http://localhost:8002/docs |
| Elasticsearch | 9200 | **9201** | http://localhost:9201 |
| Kafka | 9092 | 9092 (same) | -- |
| Spark Master UI | 8080 | 8080 (same) | http://localhost:8080 |
| Spark Worker | 8081 | **8082** | http://localhost:8082 |
| HDFS NameNode | 9870 | 9870 (same) | http://localhost:9870 |
| HDFS DataNode | 9864 | 9864 (same) | http://localhost:9864 |
| Schema Registry | 8082 | **8084** | http://localhost:8084 |
| Zookeeper | 2181 | 2181 (same) | -- |
| Prometheus | 9090 | 9090 (same) | http://localhost:9090 |
| Grafana | 3000 | **3030** | http://localhost:3030 (admin/admin) |

> **Chú ý:** `docker-compose.boot.yml` (stack production chạy thực tế) remap
> một số host port để tránh xung đột với dev stack: ES → 9201, NLP → 8002,
> Spark Worker → 8082, Schema Registry → 8084, Grafana → 3030. Access bên
> trong container (ES_URL, SENTIMENT_URL...) vẫn dùng service name + container
> port (9200/8000/8081/8082/3000), không đổi.

---

## Data Producers

All producers write to the same Kafka topic (`social-media-topic`) for unified processing.

| Producer | Source | Auth Required | Rate |
|---|---|---|---|
| Simulated | Sentiment140 CSV | No | Configurable (default 2 msg/s) |
| Reddit | PRAW API | OAuth2 | Real-time stream |
| YouTube | Data API v3 | API key | Poll every 30s |
| NewsAPI | NewsAPI.org | API key | Poll every 60s |
| HackerNews | Firebase API | No | Poll every 60s |
| RSS Feeds | RSS/Atom | No | Poll every 180s |
| Data Bot | Multi-source | Mixed | Continuous |

---

## Performance

| Component | Throughput | Latency |
|---|---|---|
| Kafka Producer | ~15,000 msg/sec | N/A |
| Spark Streaming | ~10,000 msg/sec | ~500ms (micro-batch) |
| FastAPI NLP | ~500 req/sec | ~10ms/req |
| ES Ingestion | Bulk optimized | <1s producer-to-dashboard |
| Dashboard Refresh | N/A | 2s (WebSocket push) |

---

## Project Structure

```text
bigdata/
├── src/
│   ├── producers/              # Kafka producers (7 data sources)
│   │   ├── base_producer.py    # Shared boilerplate (factory, logging, shutdown)
│   │   ├── simulated_producer.py
│   │   ├── reddit_producer.py
│   │   ├── youtube_producer.py
│   │   ├── newsapi_producer.py
│   │   ├── hackernews_producer.py
│   │   ├── rss_producer.py
│   │   └── data_bot.py
│   ├── processing/             # Spark streaming & batch jobs
│   │   ├── spark_processor.py  # Main streaming pipeline
│   │   ├── batch_analysis.py   # Daily aggregate computation
│   │   └── ml_train_pipeline.py # Logistic Regression training
│   ├── dashboard/              # Real-time dashboard server
│   │   ├── realtime_server.py  # WebSocket + REST API (port 8008)
│   │   ├── streamlit_app.py    # Alternative Streamlit dashboard
│   │   └── frontend/           # React TypeScript + Vite + Recharts
│   ├── crawler/                # Web crawling subsystem
│   │   ├── crawler_service.py
│   │   ├── search_crawler.py
│   │   └── web_scraper.py
│   └── alerting/               # Sentiment alerting
│       └── sentiment_alert.py
├── nlp/
│   ├── sentiment_service.py    # FastAPI NLP microservice (port 8000)
│   ├── preprocess.py           # Shared Unicode-safe cleaner (Spark + FastAPI)
│   ├── language_router.py      # VN/EN language detection
│   ├── fallback.py             # VADER (EN) / underthesea (VN) fallback
│   ├── model_loader.py         # ONNX XLM-R model loader
│   └── finetune/               # Fine-tune + evaluate scripts
├── docker/
│   ├── Dockerfile.sentiment    # FastAPI container
│   ├── Dockerfile.alerting     # Alerting container
│   └── spark/
│       ├── Dockerfile
│       └── requirements.txt
├── docker-compose.yml          # Full stack (13+ services)
├── docker-compose.prod.yml     # Prod overrides (TLD domain, auth, resource caps)
├── monitoring/
│   ├── prometheus.yml
│   ├── grafana-datasource.yml
│   └── grafana-dashboard.json
├── schemas/
│   └── social_media_message.avsc  # Avro schema
├── scripts/                    # Utility scripts
├── tests/
│   ├── test_base_producer.py   # 27 unit tests
│   ├── test_producers.py       # 10 integration tests
│   └── test_crawler.py         # Crawler tests
├── docs/                       # Documentation
├── .env.example
├── requirements.txt
├── QUICKSTART.md
└── README.md
```

---

## Test Coverage

**2026-09-22 measured: 483 collected · 475 passed / 8 skipped; `--cov=src`
83%** (supersedes the 2026-09-20 "469 collected · 453 passed · 74%" figure,
which was itself a correction of the 85% a badge once claimed; earlier runs
measured 48–51% with a narrower `--cov` set, superseded).
Notable suites:

```text
tests/test_security.py            44 tests -- SSRF allowlist, WS upgrade auth,
                                             path traversal, rate limits, input caps
tests/test_integration_app.py     15 tests -- live dashboard WS/REST -> demo fake-ES
tests/test_base_producer.py       27 tests -- StatsTracker, make_producer, send_to_kafka,
                                             shutdown hooks, record builder, config validation
tests/test_producers.py           14 tests -- simulated CSV parsing, Reddit auth, YouTube,
                                             NewsAPI, HackerNews, RSS data collection
tests/test_nlp_*                  64 tests -- NLP service, multi-lang, concurrency
                                             (singleton thread-safety, detect-language-once)
tests/test_crawler.py              5 tests -- URL scraping, HTML parsing, crawl orchestration
tests/test_streamlit_app.py        8 tests -- dashboard module (fake streamlit/ES/plotly)
tests/test_batch_analysis.py      12 tests -- Spark batch pipeline (stubbed pyspark)
tests/test_ml_train_pipeline.py   21 tests -- training pipeline (stubbed pyspark)
```

```bash
# Run all tests
pytest tests/ -q

# With coverage
pytest tests/ -q --cov=src --cov=nlp --cov=scripts --cov-report=term
```

---

## Environment Variables

See `.env.example` for the full reference. Key variables:

| Variable | Default | Description |
|---|---|---|
| `KAFKA_SERVERS` | `localhost:9092` | Kafka bootstrap address |
| `ES_URL` | `http://elasticsearch:9200` | Elasticsearch URL |
| `ES_INDEX` | `reddit_sentiment_index` | ES index name |
| `HDFS_PATH` | `hdfs://namenode:9000/user/hadoop/reddit_data` | HDFS Parquet path |
| `DATA_FILE` | `data/sentiment140.csv` | Simulator dataset |
| `SEND_INTERVAL` | `0.5` | Simulator message interval (s) |
| `WS_PORT` | `8008` | Dashboard server port |
| `ANOMALY_ZSCORE` | `2.5` | Anomaly detection threshold |

---

## Project Status

**Current**: Active development -- core pipeline is stable, multi-language NLP shipped, compose-based local+domain deployment (k8s/Helm/cloud retired), and security hardening applied (Kafka SASL/SCRAM + ES auth per [SECURITY-CONTRACT](docs/SECURITY-CONTRACT.md), dashboard auth, gitleaks CI). Kafka SCRAM stack verified live end-to-end 2026-08-29 (broker+ZK healthy, both listeners authed, produce/consume proven).

**Roadmap**:

- [x] Lambda Architecture (Speed + Batch layers)
- [x] 7 data source producers
- [x] Real-time WebSocket dashboard
- [x] Anomaly detection with z-score
- [x] Dashboard crawl bar with web crawling (SSRF-guarded)
- [x] Kibana dashboards with automation
- [x] Prometheus + Grafana monitoring
- [x] Kubernetes/Helm manifests (built then retired 2026-09-19 — deploy is compose-only)
- [x] Transformer-based sentiment (XLM-R via ONNX) replacing VADER as primary
- [x] Multi-language sentiment support (Vietnamese + English, language routing)
- [x] CI/CD pipeline with GitHub Actions (ruff + mypy + pytest + gitleaks)
- [x] Security hardening (ES auth, dashboard bearer token, Grafana creds, gitleaks)
- [x] Local-first deploy (docker-compose + domain, no k8s/helm/cloud dependency)
- [ ] Integration tests with Testcontainers
- [ ] Fine-tune XLM-R on own VN/EN corpus (script ready: `nlp/finetune/`)

---

## Related

- [Apache Spark Structured Streaming](https://spark.apache.org/docs/latest/structured-streaming-programming-guide.html)
- [VADER Sentiment Analysis](https://github.com/cjhutto/vaderSentiment)
- [Confluent Kafka Documentation](https://docs.confluent.io/platform/current/overview.html)
- [Elasticsearch Guide](https://www.elastic.co/guide/en/elasticsearch/reference/8.12/index.html)
