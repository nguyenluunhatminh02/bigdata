# Performance Tuning Guide

## Spark Configuration
- `spark.sql.shuffle.partitions=20` (balanced for cluster size)
- `spark.sql.adaptive.enabled=true` (dynamic coalescing)
- `spark.driver.memory=2g`, `spark.executor.memory=2g`
- `spark.serializer=org.apache.spark.serializer.KryoSerializer` (faster serialization)
- micro-batch trigger=5s (optimal balance of latency vs. throughput)

## Kafka Configuration
- `num.partitions=3` (one partition per consumer)
- `log.retention.hours=168` (7 days retention)
- `compression.type=gzip` in producer (40-60% size reduction)
- `batch.size=32768`, `linger.ms=10` (optimal throughput)

## Elasticsearch Configuration
- `indices.memory.index_buffer_size=10%`
- `refresh_interval=30s` for ingest (reduced from 1s default)
- Bulk indexing via Spark `foreachBatch`

## Producer Tuning
- `SEND_INTERVAL=0.2` for high throughput (~5 msg/s per producer)
- Avro compression: gzip
- Max 7 parallel producers (one per source)

## Memory Budget (16GB total)
- Kafka: 1GB
- Spark Master: 2GB
- Spark Worker: 2.5GB
- Elasticsearch: 2GB
- HDFS NN: 1GB | DN: 1GB
- Monitoring: ~1.5GB (Prometheus + Grafana + cAdvisor + exporter)
- Apps: ~1.5GB (Dashboard + NLP + Alerting + Alertmanager)
- Reserve: ~3GB for OS + Docker overlay
