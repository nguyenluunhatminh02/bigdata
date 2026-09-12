# Big Data Sentiment Analysis Platform

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![Spark 3.4.1](https://img.shields.io/badge/Spark-3.4.1-orange)](https://spark.apache.org/)
[![Kafka 7.3](https://img.shields.io/badge/Kafka-7.3-black)](https://kafka.apache.org/)
[![Elasticsearch 8.12](https://img.shields.io/badge/ES-8.12-success)](https://www.elastic.co/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED)](https://www.docker.com/)
[![Multi-lang](https://img.shields.io/badge/NLP-Vietnamese%20%2B%20English-blueviolet)]()
[![Cloud](https://img.shields.io/badge/Cloud-%3C%24100%2Fmo-green)]()
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![CI](https://img.shields.io/badge/CI-passing-brightgreen)]()
[![codecov](https://img.shields.io/badge/coverage-48%25-yellowgreen)]()

Real-time **multi-language** sentiment analysis platform using Lambda Architecture with large-scale data stream processing, low latency, and high reliability.

**Key capabilities**: Stream 1.6M+ tweets per dataset, process 10K msg/sec with Spark, visualize in real-time via WebSocket-pushed dashboard, detect sentiment anomalies automatically, and alert on negative spikes. **Vietnamese + English** sentiment via XLM-R (ONNX) with VADER/underthesea fallback; deployable on **cloud under $100/month** (Confluent Cloud Basic + single VM + S3).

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
    CRAWL[Web Crawler]
    CHAT[Chatbot Engine]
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
6. **Conversational Chatbot** -- Intent-based natural language queries; no external AI dependencies
7. **Web Crawler** -- On-demand crawling (Google News, RSS, single URL) triggered from chatbot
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
docker compose up -d
# then create the SCRAM users once the broker is up:
./scripts/bootstrap_kafka_security.sh --users

# 2. Run the full pipeline (auto)
.\run_pipeline.ps1

# 3. Open dashboard
# http://localhost:8008
```

**Full guide**: [QUICKSTART.md](QUICKSTART.md)

---

## Documentation

| Document | Description |
|---|---|
| [QUICKSTART.md](QUICKSTART.md) | 10-minute setup guide with step-by-step instructions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Lambda architecture, data flow, component design |
| [docs/API.md](docs/API.md) | REST API, WebSocket protocol, NLP service endpoints |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Docker Compose, K8s, production considerations |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Operations, troubleshooting, recovery procedures |
| [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) | Development setup, coding standards, PR workflow |

---

## Security

Security and data-truth decisions are pinned in two authoritative documents:

- **[docs/SECURITY-CONTRACT.md](docs/SECURITY-CONTRACT.md)** — binding contract for the security/data-truth layer: Kafka **SASL/SCRAM** auth + ACLs (no unauthenticated PLAINTEXT listeners), Elasticsearch auth **default-on** (opt out only via explicit `ES_AUTH=false`), Spark `failOnDataLoss=true` + startup offset validation, Kafka retention pinned at 168h.
- **[docs/VERIFY-REPORT.md](docs/VERIFY-REPORT.md)** — deep-research verification report behind the contract (103 agents, 24/25 claims confirmed against code/config).

Stack: **Spark 3.4.1**, **Elasticsearch 8.12**, Kafka (Confluent 7.3) authenticated via SASL/SCRAM.

---

## Service Ports

| Service | Port | URL |
|---|---|---|
| **Dashboard (HTTP + WebSocket)** | **8008** | **http://localhost:8008** |
| FastAPI NLP Service | 8000 | http://localhost:8000/docs |
| Elasticsearch | 9200 | http://localhost:9200 |
| Kafka | 9092 | -- |
| Spark Master UI | 8080 | http://localhost:8080 |
| Spark Worker | 8081 | http://localhost:8081 |
| HDFS NameNode | 9870 | http://localhost:9870 |
| HDFS DataNode | 9864 | http://localhost:9864 |
| Schema Registry | 8082 | http://localhost:8082 |
| Zookeeper | 2181 | -- |
| Prometheus | 9090 | http://localhost:9090 |
| Grafana | 3000 | http://localhost:3000 (admin/admin) |
| Kibana | 5601 | http://localhost:5601 |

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
│   │   ├── chatbot_engine.py   # Intent-based conversational queries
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
├── k8s/                        # Kubernetes manifests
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
├── kibana-setup/               # Kibana automation
├── docs/                       # Documentation
├── .env.example
├── requirements.txt
├── QUICKSTART.md
└── README.md
```

---

## Test Coverage

**2026-09-12 measured: 338 passed / 8 skipped, coverage 48%** (not the 85% a
badge once claimed — corrected; later runs measured 51% with `--cov=src
--cov=nlp --cov=scripts`, so 48% is a conservative floor). Notable suites:

```text
tests/test_security.py            34 tests -- SSRF allowlist, WS upgrade auth,
                                             path traversal, rate limits, input caps
tests/test_integration_app.py     13 tests -- live dashboard WS/REST -> demo fake-ES
tests/test_base_producer.py       27 tests -- StatsTracker, make_producer, send_to_kafka,
                                             shutdown hooks, record builder, config validation
tests/test_producers.py           14 tests -- simulated CSV parsing, Reddit auth, YouTube,
                                             NewsAPI, HackerNews, RSS data collection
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

**Current**: Active development -- core pipeline is stable, multi-language NLP shipped, cloud migration documented under a $100/mo budget, and security hardening applied (Kafka SASL/SCRAM + ES auth per [SECURITY-CONTRACT](docs/SECURITY-CONTRACT.md), dashboard auth, gitleaks CI). Kafka SCRAM stack verified live end-to-end 2026-08-29 (broker+ZK healthy, both listeners authed, produce/consume proven).

**Roadmap**:

- [x] Lambda Architecture (Speed + Batch layers)
- [x] 7 data source producers
- [x] Real-time WebSocket dashboard
- [x] Anomaly detection with z-score
- [x] Chatbot with web crawling
- [x] Kibana dashboards with automation
- [x] Prometheus + Grafana monitoring
- [x] Kubernetes manifests
- [x] Transformer-based sentiment (XLM-R via ONNX) replacing VADER as primary
- [x] Multi-language sentiment support (Vietnamese + English, language routing)
- [x] CI/CD pipeline with GitHub Actions (ruff + mypy + pytest + gitleaks)
- [x] Managed cloud integrations (Confluent Cloud Basic + S3 + single VM, <$100/mo)
- [x] Security hardening (ES auth, dashboard bearer token, Grafana creds, gitleaks)
- [ ] Helm charts for Kubernetes
- [ ] Integration tests with Testcontainers
- [ ] Fine-tune XLM-R on own VN/EN corpus (script ready: `nlp/finetune/`)

---

## Related

- [Apache Spark Structured Streaming](https://spark.apache.org/docs/latest/structured-streaming-programming-guide.html)
- [VADER Sentiment Analysis](https://github.com/cjhutto/vaderSentiment)
- [Confluent Kafka Documentation](https://docs.confluent.io/platform/current/overview.html)
- [Elasticsearch Guide](https://www.elastic.co/guide/en/elasticsearch/reference/8.12/index.html)
