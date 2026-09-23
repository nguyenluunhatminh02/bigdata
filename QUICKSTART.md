# Quickstart Guide

Get the Real-Time Sentiment Analysis pipeline up and running in under 10 minutes.

---

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.10+ | 3.8+ works but 3.10+ recommended |
| Docker & Docker Compose | v2+ | For infrastructure services |
| Apache Spark | 3.3.x | Spark 3.3.0 used in Docker images |
| Java | 8 or 11 | Required by Spark |
| RAM | 8 GB+ | 16 GB recommended for all services |
| Disk | 10 GB+ | For Docker images, HDFS, and ES data |

### Dataset

The pipeline uses the **Sentiment140** dataset (1.6 million tweets). Download it from Kaggle:

```bash
# Option A: Kaggle CLI
pip install kaggle
kaggle datasets download -d kazanova/sentiment140
unzip sentiment140.zip -d bigdata/

# Option B: Manual download
# Open https://www.kaggle.com/datasets/kazanova/sentiment140
# Download and place sentiment140.csv in data/
```

---

## Step-by-Step Setup

### Step 1: Install Python Dependencies

```bash
cd c:\Users\Lenovo\Desktop\bigdata
pip install -r requirements.txt
```

### Step 2: Configure Environment

```bash
# Copy the example env file
copy .env.example .env
# Edit .env with your settings (or use defaults)
```

### Step 3: Start Infrastructure

```bash
# Windows: increase virtual memory for Elasticsearch
# (Run as Administrator in PowerShell)
wsl -d docker-desktop sysctl -w vm.max_map_count=262144

# Start all Docker services (bootstrap JAAS FIRST — the broker refuses to boot
# without it; SECURITY-CONTRACT.md §5.3. run_pipeline.ps1 does all of this
# automatically, so this manual sequence is only for step-by-step setups)
./scripts/bootstrap_kafka_security.sh
docker compose up -d
./scripts/bootstrap_kafka_security.sh --users
```

Wait 1-2 minutes for services to become healthy. Verify:

```bash
docker compose ps

# Kafka SCRAM smoke test (admin creds from bootstrap stage 1)
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-broker-api-versions --bootstrap-server localhost:9092 \
    --command-config /etc/kafka/client_admin.properties
```

Kafka + zookeeper should show `healthy` (verified end-to-end 2026-08-29;
see docs/STATUS.md). All 13+ services should show `Up` or `healthy`.

| Service | URL | Expected Status |
|---|---|---|
| Elasticsearch | http://localhost:9200 | Returns cluster info |
| Kafka | localhost:9092 | Accepts connections |
| Spark Master | http://localhost:8080 | UI visible |
| HDFS NameNode | http://localhost:9870 | UI visible |

> **Boot stack (production-like):** `docker-compose.boot.yml` remaps host
> ports to avoid clashing with the dev stack — ES → **9201**, NLP → **8002**,
> Spark Worker → **8082**, Schema Registry → **8084**, Grafana → **3030**.
> The commands in this quickstart assume the dev stack above; adjust the
> host port accordingly (container-internal URLs never change).

### Step 4: Create Elasticsearch Index

```powershell
# Run the pipeline script (handles index creation automatically)
.\run_pipeline.ps1
```

**If ES auth is on** (`ES_AUTH=true`, the default): provision the app user
`es_app` once after ES is healthy — every client (spark / dashboard /
alerting / kibana) authenticates as `es_app`, never as superuser `elastic`:

```bash
export ELASTIC_PASSWORD=<superuser-password> ES_PASSWORD=<app-user-password>
docker compose --profile provision up es-provision
```

(Script: `scripts/es_provision_app_user.sh` — idempotent, creates the
`es_app_role` + `es_app` user. Skip this step with `ES_AUTH=false` local dev.)

Or manually:

```bash
python -c "
import json, urllib.request
mapping = json.dumps({
  'mappings': {
    'properties': {
      'timestamp': {'type': 'date', 'format': 'yyyy-MM-dd HH:mm:ss||epoch_millis'},
      'sentiment_label': {'type': 'keyword'},
      'subreddit': {'type': 'keyword'},
      'author': {'type': 'keyword'},
      'body': {'type': 'text'},
      'comment_id': {'type': 'keyword'},
      'sentiment_score': {'type': 'float'}
    }
  }
})
req = urllib.request.Request('http://localhost:9200/reddit_sentiment_index',
    data=mapping.encode(), headers={'Content-Type': 'application/json'}, method='PUT')
urllib.request.urlopen(req)
print('Index created')
"
```

### Step 5: Run the Kafka Producer

Choose a data source:

**Simulated (Sentiment140 dataset -- no API keys needed):**

```bash
# Windows (PowerShell)
$env:KAFKA_SERVERS="localhost:9092"
python src/producers/simulated_producer.py

# Linux/Mac
KAFKA_SERVERS=localhost:9092 python src/producers/simulated_producer.py
```

**Reddit live stream (requires API credentials):**

```bash
$env:REDDIT_CLIENT_ID="your_client_id"
$env:REDDIT_CLIENT_SECRET="your_client_secret"
$env:SUBREDDIT_NAME="all"
$env:SEARCH_KEYWORD="AI"
python src/producers/reddit_producer.py
```

**Other sources**:

| Producer | API Key | Command |
|---|---|---|
| YouTube | `YOUTUBE_API_KEY` | `python src/producers/youtube_producer.py` |
| NewsAPI | `NEWSAPI_KEY` | `python src/producers/newsapi_producer.py` |
| HackerNews | None | `python src/producers/hackernews_producer.py` |
| RSS Feeds | None | `python src/producers/rss_producer.py` |
| Data Bot (multi) | Optional | `python src/producers/data_bot.py` |

### Step 6: Submit the Spark Streaming Job

```bash
# Via Docker (submit profile)
docker compose --profile submit run spark-submit

# Or manually inside the Spark container
docker exec -e PYSPARK_PYTHON=python3 spark-master /spark/bin/spark-submit \
    --master spark://spark-master:7077 \
    --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.3.0,org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 \
    --conf spark.es.nodes=elasticsearch --conf spark.es.port=9200 \
    --conf spark.es.nodes.wan.only=true --conf spark.es.mapping.id=comment_id \
    --conf spark.pyspark.python=python3 \
    --driver-memory 1g --executor-memory 1g \
    /opt/bitnami/spark/jobs/spark_processor.py
```

### Step 7: Launch the Dashboard

```bash
# Build the React frontend (first time only)
cd src/dashboard/frontend
npm install
npm run build
cd ../..

# Start the dashboard server
$env:ES_URL="http://localhost:9200"
python src/dashboard/realtime_server.py
```

### Step 8: Open the Dashboard

Navigate to **http://localhost:8090** in your browser (Caddy reverse proxy —
the dashboard's own loopback binding on :8008 stays internal).

You should see:
- Real-time sentiment distribution (POSITIVE / NEUTRAL / NEGATIVE)
- Live comment feed with sentiment scores
- Average sentiment score trend
- Subreddit breakdown
- Anomaly detection alerts

---

## One-Command Pipeline

The `run_pipeline.ps1` script automates Steps 3-7:

```powershell
# Simulated data (default)
.\run_pipeline.ps1

# Reddit live stream
.\run_pipeline.ps1 -Reddit -Keyword "AI" -Subreddit "all"
```

---

## Quick Verification

After starting the pipeline, verify data is flowing:

```bash
# Check Kafka topic (SCRAM-auth required — consumer.config from bootstrap)
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-console-consumer --bootstrap-server localhost:9092 \
    --consumer.config /etc/kafka/client_admin.properties \
    --topic social-media-topic --from-beginning --max-messages 3

# Check Elasticsearch index
curl -X GET "http://localhost:9200/reddit_sentiment_index/_count"

# Check Elasticsearch documents
curl -X GET "http://localhost:9200/reddit_sentiment_index/_search?size=3"

# Check Spark job logs
docker exec spark-master cat /opt/bitnami/spark/jobs/spark_processor.log | tail -20
```

---

## Troubleshooting

### Elasticsearch fails to start

```
Error: max virtual memory areas vm.max_map_count is too low
```

```bash
# Docker Desktop (Windows - via WSL)
wsl -d docker-desktop sysctl -w vm.max_map_count=262144

# Linux
sudo sysctl -w vm.max_map_count=262144

# Make permanent
echo "vm.max_map_count=262144" | sudo tee -a /etc/sysctl.conf
```

### Kafka connection refused

```bash
# Check logs
docker compose logs kafka

# Verify Zookeeper is healthy first
docker compose logs zookeeper

# Restart both
docker compose restart zookeeper kafka
```

### Spark cannot connect to Kafka

```bash
# Check network connectivity
docker exec spark-master ping kafka

# Verify Kafka is listening on internal port
docker exec kafka kafka-broker-api-versions --bootstrap-server kafka:29092
```

### No data in Elasticsearch

```bash
# Check if producer is running
# Check Spark processor logs
docker exec spark-master cat /opt/bitnami/spark/jobs/spark_processor.log | grep ERROR

# Verify Kafka has messages (SCRAM-auth required — see Quick Verification above)
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-console-consumer --bootstrap-server localhost:9092 \
    --consumer.config /etc/kafka/client_admin.properties \
    --topic social-media-topic --from-beginning --max-messages 3
```

### Dashboard shows "connection refused"

```bash
# Ensure ES_URL points to the right host
# From host: http://localhost:9200
# From Docker: http://elasticsearch:9200
$env:ES_URL="http://localhost:9200"
python src/dashboard/realtime_server.py
```

### WebSocket not connecting

- Check browser console for errors
- Ensure `WS_PORT=8008` is not blocked by firewall
- Verify the dashboard server is running: `http://localhost:8090/api/health`
  (Caddy entry point; direct `http://localhost:8008/api/health` works if the
  dashboard is reachable)

### "ModuleNotFoundError" when running producers

```bash
# Always run from the project root directory
cd c:\Users\Lenovo\Desktop\bigdata

# Ensure dependencies are installed
pip install -r requirements.txt
```

---

## Next Steps

1. [Architecture Overview](docs/ARCHITECTURE.md) -- understand the full system design
2. [API Reference](docs/API.md) -- REST and WebSocket endpoint documentation
3. [Deployment Guide](docs/DEPLOYMENT.md) -- production deployment considerations
4. [Contributing](docs/CONTRIBUTING.md) -- how to add new data sources and features
