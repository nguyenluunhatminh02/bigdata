# Deployment Guide

## Deployment Options

1. **Docker Compose (Dev/Staging)** — Single-node, all services on one machine
2. **Docker Compose + Domain (Production)** — `docker-compose.prod.yml`, TLS
   via reverse proxy, local single VM (the live deploy path for this repo)
3. ~~**Kubernetes (Production)**~~ — **RETIRED 2026-09-19** — multi-node HA
   manifests in `k8s/` were removed with user approval; deploy is
   compose-only. Cloud/Helm layers (`helm/`, `deploy/cloud/`,
   `docker-compose.cloud.yml`) are retired likewise.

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

elasticsearch → elasticsearch-exporter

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
6. Schema Registry + Prometheus + cAdvisor (parallel)
8. Grafana (after Prometheus)
9. Sentiment Service + Alerting Service (after ES)
10. Spark Submit (after Kafka + ES + Spark Master)

---

## Production Deployment (docker-compose + domain, single VM)

The production path is `docker-compose.prod.yml` layered over the base
compose file on one VM with a domain name. Kubernetes/Helm are **retired**
(removed 2026-09-19 — see Deployment Options).

### Production Variant

```bash
# Infra plus production overrides (TLS-ready, auth forced on)
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

`docker-compose.prod.yml` enforces, among others:

- **TLS/domain**: set `DOMAIN` (the domain name) so services bind + a reverse
  proxy (Caddy/nginx on the VM) terminates TLS at `https://<DOMAIN>`.
- **Auth fail-closed**: `GRAFANA_PASSWORD` is required (`:?...` — refuses to
  render if unset), `ES_AUTH` on with `ELASTIC_PASSWORD` required, dashboard
  `DASHBOARD_AUTH=on` with a real `DASHBOARD_TOKEN`.
- **Resource caps**: per-service `deploy.resources.limits` so one service
  cannot starve the stack (see "Resource Limits" below).

**One-time ES app-user provision** (after ES is healthy, ES auth is on by
default): every client authenticates as `es_app`, provision it once:

```bash
export ELASTIC_PASSWORD=<superuser-password> ES_PASSWORD=<app-user-password>
docker compose --profile provision up es-provision
```

(Idempotent; script: `scripts/es_provision_app_user.sh`. This replaced the
retired `k8s/elasticsearch/provision-job.yaml` — without it the stack
fail-closes under ES auth.)

### Service Dependencies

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
| `elasticsearch_data` | Elasticsearch | Snapshot to local backup dir (`scripts/es_backup.sh`) + offsite copy |
| `hadoop_namenode` | HDFS NameNode | Snapshot + fsimage export |
| `hadoop_datanode` | HDFS DataNode | Replication handles loss |
| `kafka_data` | Kafka | Retained for 7 days; replicate topics |
| `prometheus_data` | Prometheus | Remote write to long-term storage |

### Networking

- **Docker Compose**: All services on a bridge network `bigdata_net`
- **External access (2026-09-23)**: None of the bigdata ports are exposed on
  the host except the Caddy reverse proxy — **host `:8090` → Caddy :8080**
  (`docker-compose.boot.yml`, project `bigdata-boot`). Caddy routes
  `/api/analyze` → `analyzer:8010` (the dashboard's websockets server cannot
  read a POST body) and everything else (SPA, `/api/*`, WebSocket) →
  `dashboard:8008`.
- **Public (Cloudflare Tunnel)**: `sentiment.caphesuachua.blog` → tunnel
  `lxd-cluster` (user systemd `cloudflared-tunnel.service`, enabled) →
  `http://127.0.0.1:8090` → Caddy. TLS at Cloudflare edge; no router ports
  opened. SPA/WS/auth all same-origin — no CORS/CSP changes, no bundle rebuild
  (all API paths are relative).
- WebSocket through the proxy: upgrade + `dashboard-auth.<token>` subprotocol
  pass through Caddy and cloudflared unchanged.
- **Local entry**: `http://localhost:8090` (spark-master owns host 8080).
- Kibana (5601) was removed from the stack on 2026-09-23 (both compose files +
  container). Grafana stays internal-only.

### Security

**IMPORTANT**: The default configuration disables security for development convenience. For production:

1. **Elasticsearch**: Enable `xpack.security.enabled=true`, configure TLS, set passwords
2. **Kafka**: Enable SASL/SCRAM or SSL authentication, encrypt inter-broker traffic
3. **Grafana**: Change default admin password, enable OAuth if possible
4. **Reverse Proxy**: Terminate TLS, set up OAuth2/OIDC for dashboard access
5. **Network Policies**: Restrict service-to-service communication (compose
   internal network + firewall rules on the VM)
6. **Environment Variables**: Never commit `.env` to version control. On the
   single-VM compose deploy, secrets live in the VM's `.env` (gitignored) +
   compose `env_file`; `docker-compose.prod.yml` fails closed when required
   secrets (`ELASTIC_PASSWORD`, `GRAFANA_PASSWORD`, `DASHBOARD_TOKEN`) are
   unset. A full secrets-manager path (Vault, external-secrets) is a future
   hardening step for multi-node — not part of the current deploy model.

### Environment Variables

Reference: See `.env.example` in the project root.

| Variable | Default | Required | Description |
|---|---|---|---|
| `KAFKA_SERVERS` | `localhost:9092` | Yes | Kafka bootstrap servers |
| `KAFKA_TOPIC` | `social-media-topic` | Yes | Kafka topic for messages |
| `ES_HOST` | `localhost` | Yes | Elasticsearch host |
| `ES_PORT` | `9200` | Yes | Elasticsearch port |
| `ES_INDEX` | `reddit_sentiment_index` | Yes | Elasticsearch index name |
| `ES_URL` | `http://elasticsearch:9200` | Yes (dashboard) | Full ES URL for dashboard — inside Docker use `elasticsearch:9200`; from the host use `localhost:9200` |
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
| `NEG_THRESHOLD_PCT` | `25` | No | Alert threshold (% negative) — alerting daemon reads this, not `THRESHOLD` |
| `ALERT_WINDOW` | `120` | No | Alert look-back window (seconds) — not `WINDOW_MINUTES` |
| `CHECK_INTERVAL` | `30` | No | Alert poll interval (seconds) — matches alerting daemon default |
| `ADMIN_USER` / `CLIENT_USER` | `admin` / `client` | No | SCRAM account names created by `scripts/bootstrap_kafka_security.sh`; `ADMIN_PASS`/`CLIENT_PASS` are fail-hard in prod-like envs |
| `DEV_MODE` | -- | No | Force explicit `ADMIN_PASS`/`CLIENT_PASS` even on dev hosts (CI/cloud) |
| `SNAPSHOT_REPO` / `BACKUP_DIR` | `sentiment_backup` / `/usr/share/elasticsearch/data/snapshots` | No | `scripts/es_backup.sh` snapshot repo + data-dir location. `BACKUP_DIR` lives inside the `elasticsearch_data` Docker volume — size the volume with it |
| `ES_AUTH` | `true` | Yes (prod) | ES auth on by default (`xpack.security.enabled`); prod compose requires `ELASTIC_PASSWORD`. Dev opt-out only via explicit `ES_AUTH=false` |
| `ELASTIC_PASSWORD` / `ES_USERNAME` / `ES_PASSWORD` | -- | Yes (prod) | ES superuser password + app user (`es_app`) credentials; clients read `ES_USERNAME`/`ES_PASSWORD` |
| `DASHBOARD_AUTH` / `DASHBOARD_TOKEN` | `off` / -- | Yes (prod) | Bearer-token gate on REST + WS; prod compose defaults `on` and requires a real token |
| `CRAWL_ALLOWED_HOSTS` | -- | No | Comma-separated allowlist for crawl-bar scraping (SSRF guard); empty = crawling disabled |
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

Backups are driven by the hardened **`scripts/es_backup.sh`** (auth-aware,
env-configurable; env contract in the script header): `ES_HOST` (localhost),
`ES_PORT` (9200), `ES_INDEX` (default `reddit_sentiment_index`),
`SNAPSHOT_REPO` (default `sentiment_backup`),
`BACKUP_DIR` (default `/usr/share/elasticsearch/data/snapshots`),
`ES_USERNAME`/`ES_PASSWORD` — **required** with prod compose (`ES_AUTH=true`;
without credentials every snapshot call 401s on a healthy stack).

```bash
# Env + credentials (prod compose default has ES auth on)
export ES_USERNAME=elastic ES_PASSWORD="$ELASTIC_PASSWORD"

# Create a snapshot (registers the fs repo, then snapshots the index)
./scripts/es_backup.sh

# List snapshots / show stats / delete
./scripts/es_backup.sh --list
./scripts/es_backup.sh --stats
./scripts/es_backup.sh --delete snapshot_20260724
```

Equivalent raw API (only if you need to bypass the script — note the repo name
and location must match the script default `sentiment_backup` /
`BACKUP_DIR`):

```bash
# Register a snapshot repository
curl -sf -u "$ES_USERNAME:$ES_PASSWORD" -X PUT "localhost:9200/_snapshot/sentiment_backup" \
  -H 'Content-Type: application/json' -d'
{ "type": "fs", "settings": { "location": "/usr/share/elasticsearch/data/snapshots" } }'

# Create a snapshot
curl -sf -u "$ES_USERNAME:$ES_PASSWORD" -X PUT "localhost:9200/_snapshot/sentiment_backup/snapshot_$(date +%Y%m%d)"

# Restore from snapshot
curl -sf -u "$ES_USERNAME:$ES_PASSWORD" -X POST "localhost:9200/_snapshot/sentiment_backup/snapshot_20260724/_restore"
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
