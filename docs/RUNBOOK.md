# Operations Runbook

Standard operating procedures for the Real-Time Sentiment Analysis platform.

---

## Startup Sequence

When starting the system from scratch, services must be started in dependency order:

### Automated Start

```powershell
.\run_pipeline.ps1
```

This script handles dependency ordering, waits for health checks, creates the ES index, starts the producer, submits the Spark job, and launches the dashboard.

### Manual Start (Step-by-Step)

```bash
# Step 1: Infrastructure
# Kafka SCRAM bootstrap — MUST run before the first kafka start (broker refuses
# to boot without the JAAS file; SECURITY-CONTRACT.md §5.3).
# Credentials: dev hosts fall back to documented dev-only defaults. In any
# prod-like env (CI/cloud), ADMIN_PASS / CLIENT_PASS MUST be exported or the
# script fails hard before touching anything.
#   ADMIN_USER / CLIENT_USER — SCRAM account names (dev defaults admin/client).
#   KAFKA_CONTAINER / ZK_CONNECT — only needed if you renamed services.
#   DEV_MODE=1 — force explicit creds everywhere (CI/cloud hardening).
./scripts/bootstrap_kafka_security.sh
docker compose up -d zookeeper
docker compose up -d kafka
# Create the SCRAM users (via ZooKeeper — works while the broker is starting).
./scripts/bootstrap_kafka_security.sh --users
docker compose up -d namenode datanode
docker compose up -d elasticsearch
docker compose up -d spark-master spark-worker
docker compose up -d prometheus grafana

# Step 2: Verify all services healthy
docker compose ps

# Step 3: Create ES index
# (see QUICKSTART.md for index creation command)

# Step 4: Start producer
python src/producers/simulated_producer.py

# Step 5: Submit Spark job
docker compose --profile submit run spark-submit

# Step 6: Start dashboard
python src/dashboard/realtime_server.py
```

### Verification Checklist

After startup, verify:

```
1. http://localhost:9200/_cluster/health      → status: "yellow" or "green"
2. http://localhost:8080                       → Spark Master UI visible
3. http://localhost:9870                       → HDFS NameNode UI visible
4. docker compose ps                           → kafka + zookeeper "healthy"
5. http://localhost:8090/api/health            → status: "ok"
6. http://localhost:8090                       → Dashboard loads (via Caddy)
```

> Step 1 assumes the dev stack (`docker compose up -d`). Under the boot
> stack (`docker-compose.boot.yml`) ES's host port is **9201** instead.
> Dashboard checks (5–6) go through the Caddy proxy on 8090 in both stacks.

Kafka SCRAM smoke test (verified working 2026-08-29):

```bash
# SCRAM login as admin on the external listener (uses the bootstrap-generated
# client_admin.properties; -e KAFKA_OPTS keeps the ZK client anonymous)
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-broker-api-versions --bootstrap-server localhost:9092 \
    --command-config /etc/kafka/client_admin.properties

# List / describe topics
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-topics --bootstrap-server localhost:9092 \
    --command-config /etc/kafka/client_admin.properties --list

# Produce a few records reliably (kafka-console-producer with <<< stdin can
# exit before its linger window flushes — use perf-test or --batch-size 1 for
# ad-hoc sends)
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-producer-perf-test --producer-props bootstrap.servers=localhost:9092 \
    --topic social-media-topic --num-records 5 --record-size 100 \
    --throughput -1 --producer.config /etc/kafka/client_admin.properties

# Offsets advance + records readable back
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-consumer-groups --bootstrap-server localhost:9092 \
    --command-config /etc/kafka/client_admin.properties --list
```

> Note: all admin CLI examples below use `localhost:9092` without auth. With
> SCRAM enforced (contract §1) they need `--command-config /etc/kafka/
> client_admin.properties` like the smoke test above.

---

## Checking Service Health

### Docker Health Checks

All services have built-in Docker health checks. Check status:

```bash
# Overall status
docker compose ps

# Detailed health for a specific service
docker inspect --format='{{json .State.Health}}' elasticsearch | python -m json.tool
```

### Elasticsearch Health

```bash
# Cluster health
curl -s http://localhost:9200/_cluster/health | python -m json.tool

# Index health
curl -s http://localhost:9200/_cat/indices?v

# Index stats
curl -s http://localhost:9200/reddit_sentiment_index/_stats
```

### Kafka Health

```bash
# All CLI tools need SCRAM credentials (security.contract §1).
# Option A: the one-liner with inline env (KAFKA_OPTS keeps ZK anonymous)
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-topics --bootstrap-server localhost:9092 \
    --command-config /etc/kafka/client_admin.properties --list

# Option B: set it once in your shell
export KAFKA_OPTS='-Dzookeeper.sasl.client=false'
docker exec kafka kafka-topics --bootstrap-server localhost:9092 \
    --command-config /etc/kafka/client_admin.properties \
    --describe --topic social-media-topic

# Consumer group status
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-consumer-groups --bootstrap-server localhost:9092 \
    --command-config /etc/kafka/client_admin.properties \
    --describe --group spark-sentiment-consumer
```

### Spark Health

```bash
# Check Spark master UI
curl -s http://localhost:8080

# Check running applications
docker exec spark-master /spark/bin/spark-submit --version

# View Spark processor logs
docker exec spark-master cat /opt/bitnami/spark/jobs/spark_processor.log | tail -50
```

### Dashboard Health

```bash
# REST API health (through the Caddy entry point)
curl -s http://localhost:8090/api/health

# Stats endpoint
curl -s http://localhost:8090/api/stats?range=5m

# Check Python process
Get-Process -Name python | Where-Object { $_.CommandLine -match "realtime_server" }
```

---

## Common Failure Modes

### 1. Elasticsearch Fails to Start

**Symptoms**: Container exits immediately, logs show `vm.max_map_count` error.

**Root Cause**: Linux kernel parameter `vm.max_map_count` too low (default 65530).

**Resolution**:

```bash
# Fix (Linux)
sudo sysctl -w vm.max_map_count=262144

# Make permanent
echo "vm.max_map_count=262144" | sudo tee -a /etc/sysctl.conf

# Docker Desktop (Windows / macOS)
wsl -d docker-desktop sysctl -w vm.max_map_count=262144
```

Then restart: `docker compose restart elasticsearch`

### 2. Kafka Connection Refused

**Symptoms**: Producers or Spark cannot connect to Kafka.

**Root Cause**: Kafka not started, or producers using wrong bootstrap address.

**Resolution**:

```bash
# Check Kafka logs
docker compose logs kafka

# Verify Zookeeper is healthy
docker compose logs zookeeper

# Restart both
docker compose restart zookeeper kafka

# If using Docker host networking, verify advertised listeners
docker exec kafka env | grep ADVERTISED
```

**Key insight**: Inside Docker, producers must use `kafka:29092`; from host, use `localhost:9092`.

### 3. Spark Job Fails with ClassNotFoundException

**Symptoms**: Spark application fails immediately, logs show missing class.

**Root Cause**: Missing or mismatched Spark packages.

**Resolution**:

```bash
# Verify package versions match Spark version
# Spark 3.3.0 requires:
#   org.apache.spark:spark-sql-kafka-0-10_2.12:3.3.0
#   org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0

# If the Spark job fails with ClassNotFoundException, also confirm the
# connector version matches BOTH docker/submit/entrypoint.sh AND
# run_pipeline.ps1 (all must be 3.3.0).

# If running outside Docker, check local Spark version
spark-submit --version

# Clean Maven cache and retry
docker exec spark-master rm -rf /root/.ivy2/
```

### 4. No Data in Elasticsearch

**Symptoms**: Dashboard shows empty stats, `_count` returns 0.

**Root Cause**: Producer not running, Spark not consuming, or pipeline issue.

**Debugging Steps**:

```bash
# 1. Check producer is sending (SCRAM-auth required, contract §1)
docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' kafka \
    kafka-console-consumer --bootstrap-server localhost:9092 \
    --consumer.config /etc/kafka/client_admin.properties \
    --topic social-media-topic --from-beginning --max-messages 5

# 2. Check Spark is consuming
docker exec spark-master cat /opt/bitnami/spark/jobs/spark_processor.log | tail -30

# 3. Check ES index exists
curl -s http://localhost:9200/_cat/indices?v

# 4. Check ES mapping
curl -s http://localhost:9200/reddit_sentiment_index/_mapping | python -m json.tool

# 5. Verify timestamp field format
# Required: "timestamp":{"type":"date","format":"yyyy-MM-dd HH:mm:ss||epoch_millis"}
```

### 5. Out of Memory (OOM)

**Symptoms**: Container killed, Docker logs show `137` exit code.

**Root Cause**: Service exceeds allocated memory limit.

**Resolution**:

```bash
# Increase Docker Compose resource limits
docker compose.yml:
  elasticsearch:
    deploy:
      resources:
        limits:
          memory: 4G

# For ES, increase heap size
ES_JAVA_OPTS=-Xms2g -Xmx2g

# For Spark, reduce batch size or increase executor memory
# Edit spark_processor.py
.config("spark.executor.memory", "4g")

# For Kafka: DO NOT lower retention below the 168h contract window
# (SECURITY-CONTRACT.md §1.6) — it widens silent data-loss under
# failOnDataLoss. Prefer pruning old Parquet on HDFS instead:
#   hdfs dfs -rm -r /user/hadoop/reddit_data/$(date -d '7 days ago' +%Y%m%d)
```

### 6. Disk Space Full

**Symptoms**: Services fail to write data, Docker volume space exhausted.

**Resolution**:

```bash
# Check Docker disk usage
docker system df

# Prune unused data
docker system prune -af

# Check individual volume sizes
docker run --rm -v elasticsearch_data:/data alpine du -sh /data

# Truncate Kafka logs
docker exec kafka kafka-log-dirs --bootstrap-server localhost:9092 --describe

# Clean old Parquet files from HDFS
hdfs dfs -rm -r -skipTrash /user/hadoop/reddit_data/$(date -d '7 days ago' +%Y-%m-%d)
```

### 7. Producer Hangs or Stalls

**Symptoms**: Dashboard data stops updating, producer log pauses for minutes.

**Root Cause**: API rate limiting, network issue, or deadlock.

**Resolution**:

```bash
# Check producer logs (separate log file per producer)
cat simulated_producer.log | tail -20

# For Reddit: API rate limit hit -- PRAW handles this automatically
# Wait 5 minutes for rate limit window to reset

# For YouTube/NewsAPI: check quota usage in Google Cloud Console / NewsAPI dashboard

# Restart producer
# Press Ctrl+C then restart
```

### 8. Dashboard WebSocket Disconnects

**Symptoms**: Browser shows "Disconnected", data stops updating.

**Root Cause**: Network issue, server restart, or ES timeout.

**Resolution**:

```bash
# Check server logs for errors
# Restart the dashboard server
$env:ES_URL="http://localhost:9200"; python src/dashboard/realtime_server.py

# If behind a proxy, ensure WebSocket upgrade handling is configured:
# nginx: proxy_set_header Upgrade $http_upgrade;
#         proxy_set_header Connection "upgrade";
```

---

## Performance Troubleshooting

### Slow ES Queries

```bash
# Check query performance
curl -s http://localhost:9200/reddit_sentiment_index/_search?pretty \
    -H 'Content-Type: application/json' -d'{
    "size": 0,
    "query": {"range": {"timestamp": {"gte": "now-1h"}}},
    "aggs": {"labels": {"terms": {"field": "sentiment_label", "size": 10}}}
}' | grep -E "took|timed_out"

# Optimize index
curl -X PUT http://localhost:9200/reddit_sentiment_index/_settings \
    -H 'Content-Type: application/json' -d'{
    "index": {
        "refresh_interval": "5s",
        "number_of_replicas": 1
    }
}'

# Force merge (read-only indices)
curl -X POST http://localhost:9200/reddit_sentiment_index/_forcemerge?max_num_segments=5
```

### High Spark Streaming Lag

```bash
# Check streaming metrics in Spark UI at http://localhost:8080
# Look for: Input Rate, Processing Rate, Batch Duration

# Tune Spark parameters in spark_processor.py:
# - Increase spark.sql.shuffle.partitions
# - Increase spark.streaming.kafka.maxRatePerPartition
# - Decrease trigger interval (e.g., to "10 seconds")
# - Increase driver/executor memory

# Check checkpoint location for lag
hdfs dfs -ls /user/hadoop/checkpoints/
```

### Kafka Consumer Lag

```bash
# Check consumer group lag
docker exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 \
    --group spark-sentiment-consumer --describe

# LAG column shows backlog. If LAG keeps growing:
# - Spark processing is slower than production rate
# - Add more Spark partitions or increase executor count
# - Increase number of Kafka partitions
```

---

## Log Locations

| Component | Log Location | Key Patterns to Watch |
|---|---|---|
| Kafka Producer (simulated) | `./simulated_producer.log` | `Dataset ready`, `Kafka error`, `Stats:` |
| Kafka Producer (reddit) | `./reddit_producer.log` | `Streaming from`, `Comment error` |
| Spark Processor | Docker: `/opt/bitnami/spark/jobs/spark_processor.log` | `Batch`, `HDFS write OK`, `ES write FAILED` |
| Spark Master | `docker logs spark-master` | `Registering worker`, `Job finished` |
| Spark Worker | `docker logs spark-worker` | `Registering with master`, `Executor added` |
| Dashboard Server | stdout (console) | `Polling ES`, `WebSocket`, `Anomaly` |
| Alerting Service | stdout (console) | `NORMAL`, `ALERT CRITICAL` |
| Kafka | `docker logs kafka` | `Leader election`, `Client disconnected` |
| Elasticsearch | `docker logs elasticsearch` | `recovery finished`, `out of memory` |
| Prometheus | `docker logs prometheus` | `Target down`, `Scrape failed` |
| Grafana | `docker logs grafana` | `Login attempt`, `Dashboard saved` |

### Key Log Patterns

```regex
# Success indicators
"Dataset ready: \d+ valid records"
"HDFS write OK"
"ES write OK"
"sentiment_analysis" started
"Pipeline đã khởi động"

# Warning indicators
"ES write FAILED"
"HDFS write FAILED"
"DLQ Batch"
"Backoff: \d+ errors"
"Kafka error:"

# Error indicators
"Error querying Elasticsearch"
"Failed to send webhook alert"
"Stream error:"
"ModuleNotFoundError"
"FileNotFoundError"
```

---

## Alert Meanings

| Alert | Trigger | Action |
|---|---|---|
| `ALERT CRITICAL: Negative Sentiment Spike` | Negative ratio > threshold (default 30%) in 15-min window | Investigate cause via search, check for coordinated negativity |
| `ANOMALY: negative_spike` | Z-score > 2.5 for negative ratio | Check recent comments for quality issues or real events |
| `ANOMALY: positive_surge` | Z-score > 2.5 for positive ratio | Usually benign; verify data source integrity |
| `ES write FAILED` | Spark batch failed to write to ES | Check ES cluster health, disk space, and index mapping |
| `HDFS write FAILED` | Spark batch failed to write to HDFS | Check NameNode health and disk space |
| `DLQ Batch` | Invalid records found | Inspect DLQ topic for data quality issues |
| `Kafka error` | Producer send failed | Check Kafka broker health and network |

---

## Data Recovery Procedures

### Restore from Elasticsearch Snapshot

Use the hardened **`scripts/es_backup.sh`** (auth-aware, env-configurable):

```bash
# Env contract (defaults in parentheses) — see scripts/es_backup.sh header:
#   ES_HOST (localhost)  ES_PORT (9200)  ES_INDEX (reddit_sentiment_index)
#   SNAPSHOT_REPO (sentiment_backup)  BACKUP_DIR (/usr/share/elasticsearch/data/snapshots)
#   ES_USERNAME / ES_PASSWORD — REQUIRED when ES_AUTH=true (prod compose
#   default; without them every snapshot call 401s on a healthy stack).
export ES_USERNAME=elastic ES_PASSWORD="$ELASTIC_PASSWORD"

# 1. List available snapshots
./scripts/es_backup.sh --list

# 2. Restore the desired snapshot (closes + reopens the index automatically)
./scripts/es_backup.sh --restore snapshot_20260724

# 3. Monitor restoration
curl -sf -u "$ES_USERNAME:$ES_PASSWORD" "${ES_HOST:-localhost}:${ES_PORT:-9200}/_cat/recovery?v"
```

### Backup (Create Snapshot)

```bash
# Snapshot the sentiment index (registers the repo first). Same env contract
# as restore above; without ES_USERNAME/ES_PASSWORD this 401s when ES_AUTH=true.
./scripts/es_backup.sh            # create + list
./scripts/es_backup.sh --stats    # index stats (docs / size)
./scripts/es_backup.sh --delete snapshot_20260724
```

### Reprocess from Kafka

If ES data is lost but HDFS Parquet is intact:

```bash
# 1. Re-run the Spark processor with a new checkpoint location
docker exec -e CHECKPOINT_PATH=hdfs://namenode:9000/user/hadoop/checkpoints_recovery \
    spark-master /spark/bin/spark-submit ...

# 2. Or reset the consumer group offset to replay from the beginning
docker exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 \
    --group spark-sentiment-consumer --reset-offsets --to-earliest \
    --topic social-media-topic --execute
```

### Recover from HDFS Parquet (Batch Reprocessing)

```bash
# Run the batch analysis job to recompute daily insights
docker compose --profile submit run spark-submit \
    --class src.processing.batch_analysis
```

### Full System Recovery

```bash
# 1. Stop and remove all containers (data volumes preserved)
docker compose down

# 2. Restart infrastructure (re-run Kafka bootstrap if kafka-ssl/ was removed)
./scripts/bootstrap_kafka_security.sh
docker compose up -d zookeeper kafka namenode datanode elasticsearch
./scripts/bootstrap_kafka_security.sh --users

# 3. Restore ES from snapshot
# 4. Start remaining services
docker compose up -d

# 5. If starting fresh: recreate ES index
# 6. Run pipeline
.\run_pipeline.ps1
```

### Fault-Tolerance Demo (`fault_tolerance_demo.sh`)

```bash
# Stops the Spark master/worker, feeds the pipeline, then restarts and proves
# buffered messages are replayed (self-contained script, no external doc).
# Env overrides:
#   SPARK_CONTAINER=spark-master  WORKER_CONTAINER=spark-worker  (compose names)
#   FAILOVER_DURATION=20 (s)  MONITOR_INTERVAL=2 (s)
./scripts/fault_tolerance_demo.sh
```

---

## Kafka Consumer Group Management

```bash
# List all consumer groups
docker exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 --list

# Describe group (show lag)
docker exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 \
    --describe --group spark-sentiment-consumer

# Reset offsets to beginning
docker exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 \
    --group spark-sentiment-consumer --reset-offsets --to-earliest \
    --topic social-media-topic --execute

# Reset offsets to latest (skip old messages)
docker exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 \
    --group spark-sentiment-consumer --reset-offsets --to-latest \
    --topic social-media-topic --execute

# Delete consumer group (requires no active members)
docker exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 \
    --group spark-sentiment-consumer --delete
```

---

## Elasticsearch Index Management

### Create Index

```bash
curl -X PUT "localhost:9200/reddit_sentiment_index" -H 'Content-Type: application/json' -d'
{
  "settings": {
    "number_of_shards": 2,
    "number_of_replicas": 1,
    "refresh_interval": "5s"
  },
  "mappings": {
    "properties": {
      "timestamp": {"type": "date", "format": "yyyy-MM-dd HH:mm:ss||epoch_millis"},
      "sentiment_label": {"type": "keyword"},
      "subreddit": {"type": "keyword"},
      "author": {"type": "keyword"},
      "body": {"type": "text"},
      "comment_id": {"type": "keyword"},
      "sentiment_score": {"type": "float"}
    }
  }
}'
```

### Index Rollover (ILM)

For production, configure Index Lifecycle Management:

```bash
# Create ILM policy
curl -X PUT "localhost:9200/_ilm/policy/sentiment_policy" -H 'Content-Type: application/json' -d'
{
  "policy": {
    "phases": {
      "hot": {"min_age": "0ms", "actions": {"rollover": {"max_size": "10GB", "max_age": "1d"}}},
      "warm": {"min_age": "3d", "actions": {}},
      "cold": {"min_age": "30d", "actions": {}},
      "delete": {"min_age": "90d", "actions": {"delete": {}}}
    }
  }
}'

# Create index template
curl -X PUT "localhost:9200/_index_template/sentiment_template" -H 'Content-Type: application/json' -d'
{
  "index_patterns": ["sentiment-*"],
  "template": {
    "settings": {"number_of_shards": 2, "number_of_replicas": 1},
    "mappings": { ... }
  }
}'
```

### Reindex Data

```bash
# Reindex from one index to another
curl -X POST "localhost:9200/_reindex" -H 'Content-Type: application/json' -d'
{
  "source": {"index": "reddit_sentiment_index"},
  "dest": {"index": "sentiment-000001"}
}'
```

### Delete Old Data

```bash
# Delete documents older than 7 days
curl -X POST "localhost:9200/reddit_sentiment_index/_delete_by_query" \
    -H 'Content-Type: application/json' -d'
{
  "query": {
    "range": {
      "timestamp": {
        "lt": "now-7d"
      }
    }
  }
}'
```

### Force Merge (Reduce Segments)

```bash
curl -X POST "http://localhost:9200/reddit_sentiment_index/_forcemerge?max_num_segments=1"
```

---

## Related Documentation

- [Architecture Overview](ARCHITECTURE.md)
- [Deployment Guide](DEPLOYMENT.md)
- [API Reference](API.md)
- [Quickstart Guide](../QUICKSTART.md)
