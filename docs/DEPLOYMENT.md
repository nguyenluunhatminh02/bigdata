# Deployment Guide

## Deployment Options

1. **Docker Compose (Dev/Staging)** -- Single-node, all services on one machine
2. **Kubernetes (Production)** -- Multi-node, HA, using manifests in `k8s/`
3. **Hybrid** -- Managed services (Confluent Cloud, Elastic Cloud) + self-hosted Spark

---

## Docker Compose Deployment

### Prerequisites

- Docker Engine 24+ and Docker Compose v2+
- 8 GB+ RAM allocated to Docker
- 20 GB+ free disk space
- `vm.max_map_count` set to 262144 (for Elasticsearch)

### Deployment Steps

```bash
# 1. Clone the repository
git clone <repo-url> bigdata
cd bigdata

# 2. Configure environment
cp .env.example .env
# Edit .env with your settings

# 3. Set virtual memory for Elasticsearch (Linux)
sudo sysctl -w vm.max_map_count=262144

# 4. Start all services
docker compose up -d

# 5. Verify all services are healthy
docker compose ps

# 6. Create ES index and start pipeline
.\run_pipeline.ps1
```

### Service Dependencies

```
zookeeper → kafka → schema-registry
                  → spark-submit
                  → alerting-service

elasticsearch → kibana
             → elasticsearch-exporter

prometheus → grafana

namenode → datanode

spark-master → spark-worker
```

### Startup Order

When starting manually, use this order:

1. Zookeeper (coordinator)
2. Kafka + HDFS NameNode (parallel)
3. HDFS DataNode (after NameNode)
4. Elasticsearch + Spark Master (parallel)
5. Spark Worker (after Spark Master)
6. Kibana (after ES)
7. Schema Registry + Prometheus + cAdvisor (parallel)
8. Grafana (after Prometheus)
9. Sentiment Service + Alerting Service (after ES)
10. Spark Submit (after Kafka + ES + Spark Master)

---

## Kubernetes Deployment

Kubernetes manifests are in the `k8s/` directory:

```
k8s/
├── namespace.yaml
├── zookeeper/
│   ├── statefulset.yaml
│   └── service.yaml
├── kafka/
│   ├── statefulset.yaml
│   └── service.yaml
├── elasticsearch/
│   ├── statefulset.yaml
│   └── service.yaml
├── spark/
│   ├── master-deployment.yaml
│   ├── master-service.yaml
│   ├── worker-deployment.yaml
│   └── worker-service.yaml
├── dashboard/
│   ├── deployment.yaml
│   └── service.yaml
├── sentiment-service/
│   ├── deployment.yaml
│   └── service.yaml
├── alerting/
│   ├── deployment.yaml
│   └── service.yaml
└── monitoring/
    ├── prometheus-configmap.yaml
    ├── grafana-datasource.yaml
    └── grafana-deployment.yaml
```

### Deploy to Kubernetes

```bash
# Create namespace
kubectl apply -f k8s/namespace.yaml

# Deploy infrastructure
kubectl apply -f k8s/zookeeper/
kubectl apply -f k8s/kafka/
kubectl apply -f k8s/elasticsearch/

# Deploy processing layer
kubectl apply -f k8s/spark/

# Deploy serving layer
kubectl apply -f k8s/dashboard/
kubectl apply -f k8s/sentiment-service/
kubectl apply -f k8s/alerting/

# Deploy monitoring
kubectl apply -f k8s/monitoring/
```

### Kubernetes Resource Recommendations

| Component | CPU Request | Memory Request | CPU Limit | Memory Limit | Replicas |
|---|---|---|---|---|---|
| Zookeeper | 0.5 | 512 Mi | 1 | 1 Gi | 3 |
| Kafka | 1 | 2 Gi | 2 | 4 Gi | 3 |
| Elasticsearch | 2 | 4 Gi | 4 | 8 Gi | 3 |
| Spark Master | 1 | 2 Gi | 2 | 4 Gi | 1 |
| Spark Worker | 2 | 4 Gi | 4 | 8 Gi | 3+ |
| Dashboard | 0.5 | 512 Mi | 1 | 1 Gi | 2 |
| Sentiment Service | 0.5 | 512 Mi | 1 | 1 Gi | 2 |
| Alerting Service | 0.25 | 256 Mi | 0.5 | 512 Mi | 1 |

---

## Production Considerations

### Resource Limits

Set resource limits for all containers to prevent one service from starving others:

```yaml
# Example: docker-compose resource limits
services:
  elasticsearch:
    deploy:
      resources:
        limits:
          memory: 2G
        reservations:
          memory: 1G
```

### Persistence

Ensure data volumes are backed up:

| Volume | Service | Backup Strategy |
|---|---|---|
| `elasticsearch_data` | Elasticsearch | Snapshot to S3/GCS daily |
| `hadoop_namenode` | HDFS NameNode | Snapshot + fsimage export |
| `hadoop_datanode` | HDFS DataNode | Replication handles loss |
| `kafka_data` | Kafka | Retained for 7 days; replicate topics |
| `prometheus_data` | Prometheus | Remote write to long-term storage |

### Networking

- **Docker Compose**: All services on a bridge network `bigdata_net`
- **Kubernetes**: Services in `bigdata` namespace with DNS-based discovery
- **External access**: Only expose dashboard (8008), Kibana (5601), and Grafana (3000) through a reverse proxy

### Security

**IMPORTANT**: The default configuration disables security for development convenience. For production:

1. **Elasticsearch**: Enable `xpack.security.enabled=true`, configure TLS, set passwords
2. **Kafka**: Enable SASL/SCRAM or SSL authentication, encrypt inter-broker traffic
3. **Kibana**: Enable authentication, restrict access by IP
4. **Grafana**: Change default admin password, enable OAuth if possible
5. **Reverse Proxy**: Terminate TLS, set up OAuth2/OIDC for dashboard access
6. **Network Policies**: Restrict pod-to-pod communication in Kubernetes
7. **Environment Variables**: Never commit `.env` to version control. Use secrets manager (HashiCorp Vault, Kubernetes Secrets, AWS Secrets Manager)

### Environment Variables

Reference: See `.env.example` in the project root.

| Variable | Default | Required | Description |
|---|---|---|---|
| `KAFKA_SERVERS` | `localhost:9092` | Yes | Kafka bootstrap servers |
| `KAFKA_TOPIC` | `social-media-topic` | Yes | Kafka topic for messages |
| `ES_HOST` | `localhost` | Yes | Elasticsearch host |
| `ES_PORT` | `9200` | Yes | Elasticsearch port |
| `ES_INDEX` | `reddit_sentiment_index` | Yes | Elasticsearch index name |
| `ES_URL` | `http://elasticsearch:9200` | Yes (dashboard) | Full ES URL for dashboard |
| `HDFS_PATH` | `hdfs://namenode:9000/user/hadoop/reddit_data` | Yes | HDFS Parquet path |
| `CHECKPOINT_PATH` | `hdfs://namenode:9000/user/hadoop/checkpoints` | Yes | Spark checkpoint location |
| `DATA_FILE` | `data/sentiment140.csv` | No | Simulator dataset path |
| `SEND_INTERVAL` | `0.5` | No | Simulator message interval (seconds) |
| `REDDIT_CLIENT_ID` | -- | For Reddit | Reddit API client ID |
| `REDDIT_CLIENT_SECRET` | -- | For Reddit | Reddit API client secret |
| `REDDIT_USER_AGENT` | `BigDataSentiment/1.0` | No | Reddit user agent |
| `SUBREDDIT_NAME` | `technology` | No | Subreddit to stream |
| `SEARCH_KEYWORD` | -- | No | Keyword filter for producers |
| `YOUTUBE_API_KEY` | -- | For YouTube | YouTube Data API key |
| `NEWSAPI_KEY` | -- | For NewsAPI | NewsAPI.org API key |
| `POLL_INTERVAL` | `2.0` | No | Dashboard ES poll interval (seconds) |
| `WS_PORT` | `8008` | No | Dashboard server port |
| `ANOMALY_WINDOW` | `30` | No | Z-score anomaly window size |
| `ANOMALY_ZSCORE` | `2.5` | No | Z-score anomaly threshold |
| `WEBHOOK_URL` | -- | No | Webhook URL for alerts (Slack/Discord) |
| `THRESHOLD` | `30.0` | No | Alert threshold (% negative) |
| `WINDOW_MINUTES` | `15` | No | Alert evaluation window |
| `CHECK_INTERVAL` | `60` | No | Alert check interval (seconds) |
| `USE_AVRO` | `0` | No | Enable Avro serialization |
| `SCHEMA_REGISTRY_URL` | `http://localhost:8082` | For Avro | Schema Registry URL |
| `DLQ_TOPIC` | `dead-letter-queue` | No | Dead letter queue topic |

---

## Monitoring Setup

### Prometheus

Configuration file: `monitoring/prometheus.yml`

Prometheus scrapes:
- **Kafka** (JMX Exporter on port 7071): broker metrics, topic offsets, consumer lag
- **Elasticsearch** (ES Exporter on port 9114): cluster health, index stats, query latency
- **cAdvisor** (port 8080): Docker container CPU/memory/network
- **Spark Master** (port 8080): application metrics, executor stats
- **Zookeeper** (port 8070): ensemble health, connection counts

Access Prometheus at `http://localhost:9090`.

### Grafana

Access Grafana at `http://localhost:3000` (default: admin/admin).

Pre-provisioned dashboards:
- **Infrastructure**: CPU, memory, disk, network per container
- **Kafka**: Message throughput, consumer lag, partition counts
- **Elasticsearch**: Index size, search latency, document counts

Import custom dashboards from `monitoring/grafana-dashboard.json`.

### Alerting Service

The standalone alerting service (`src/alerting/sentiment_alert.py`) queries Elasticsearch and fires webhooks:

```bash
# Run inside Docker (default)
docker compose up -d alerting-service

# Run manually
python src/alerting/sentiment_alert.py \
    --es-url http://localhost:9200 \
    --index reddit_sentiment_index \
    --threshold 30.0 \
    --window 15 \
    --interval 60 \
    --webhook https://hooks.slack.com/services/...
```

---

## Backup and Recovery

### Elasticsearch Snapshots

```bash
# Register a snapshot repository
curl -X PUT "localhost:9200/_snapshot/es_backup" -H 'Content-Type: application/json' -d'
{
  "type": "fs",
  "settings": {
    "location": "/usr/share/elasticsearch/backup"
  }
}'

# Create a snapshot
curl -X PUT "localhost:9200/_snapshot/es_backup/snapshot_$(date +%Y%m%d)"

# Restore from snapshot
curl -X POST "localhost:9200/_snapshot/es_backup/snapshot_20260724/_restore"
```

### HDFS Data

```bash
# Export HDFS data to local filesystem
hdfs dfs -get /user/hadoop/reddit_data /backup/hdfs/

# Copy Spark checkpoints
hdfs dfs -get /user/hadoop/checkpoints /backup/checkpoints/
```

### Restoration Sequence

1. Start Zookeeper, HDFS NameNode + DataNode
2. Restore HDFS data from backup
3. Start Kafka (data is transient; consumer will reprocess from last committed offset)
4. Start Elasticsearch, restore from snapshot
5. Start remaining services
6. Verify data integrity via dashboard

---

## Scaling Guidelines

### Vertical Scaling (Docker Compose)

| Component | Bottleneck | Recommendation |
|---|---|---|
| Kafka | Disk I/O | Use SSD; increase `KAFKA_LOG_SEGMENT_BYTES` for fewer segments |
| Spark | Memory | Increase `SPARK_WORKER_MEMORY` and driver/executor memory |
| ES | Memory + Heap | Increase `ES_JAVA_OPTS=-Xms4g -Xmx4g`; monitor `cluster.max_shards_per_node` |
| HDFS | Disk | Add more DataNode volumes |

### Horizontal Scaling

| Component | Method | Notes |
|---|---|---|
| Kafka | Add brokers + partitions | Rebalance consumer groups after adding |
| Spark | Add workers | Auto-discovered via master |
| ES | Add data nodes | Auto-rebalances shards |
| Producers | Multiple instances | Partition by source ID |
| Dashboard | Behind load balancer | Each instance polls ES independently |

### Throughput Tuning

```python
# Spark: Increase parallelism
.config("spark.sql.shuffle.partitions", "50")

# Kafka: Increase partitions
KAFKA_NUM_PARTITIONS: 6

# ES: Increase shards
"number_of_shards": 5,
"refresh_interval": "-1"  # Disable refresh during bulk load
```

---

## Related Documentation

- [Architecture Overview](ARCHITECTURE.md)
- [Runbook](RUNBOOK.md) -- operations and troubleshooting
- [API Reference](API.md)
- [Quickstart Guide](../QUICKSTART.md)
