# ES Migration — Local → Cloud VM

Goal: move existing ES 8.12 data (hot sentiment docs) to the new cloud VM
without data loss. Two options; pick by data size.

## Option A — Snapshot / Restore (recommended for < 100 GB)

On the OLD machine (source ES):

```bash
# Register an S3-backed snapshot repository
curl -X PUT "localhost:9200/_snapshot/s3-backup" -H 'Content-Type: application/json' -d'
{
  "type": "s3",
  "settings": {
    "bucket": "bigdata-sentiment-snapshots",
    "region": "us-east-1",
    "base_path": "es"
  }
}'

# Snapshot all indices
curl -X PUT "localhost:9200/_snapshot/s3-backup/snapshot_$(date +%Y%m%d)"
```

On the NEW VM (destination ES, same 8.12 version):

```bash
# Register the same repo (needs S3 credentials on the VM)
curl -X PUT "localhost:9200/_snapshot/s3-backup" -H 'Content-Type: application/json' -d'
{"type":"s3","settings":{"bucket":"bigdata-sentiment-snapshots","region":"us-east-1","base_path":"es"}}'

# Restore (indices created if missing)
curl -X POST "localhost:9200/_snapshot/s3-backup/snapshot_20260801/_restore" \
  -H 'Content-Type: application/json' -d '{"wait_for_completion": false}'
```

## Option B — Reindex from Parquet (for very large cold data)

If the hot index is huge, rebuild it from S3 Parquet via a Spark job
(modeled on `src/processing/batch_analysis.py`):

```python
# Rebuild reddit_sentiment_index from s3a:// Parquet
df = spark.read.parquet("s3a://bigdata-sentiment/parquet")
df.write.format("org.elasticsearch.spark.sql") \
  .option("es.nodes", "localhost").option("es.port", "9200") \
  .option("es.resource", "reddit_sentiment_index") \
  .option("es.mapping.id", "comment_id") \
  .mode("append").save()
```

## Post-migration

1. Run `python scripts/create_es_mapping.py` (idempotent) to ensure mappings
   match (including `language` keyword field from Phase 3).
2. Verify doc counts: source vs destination per index.
3. Flip the dashboard / alerting / Spark `ES_URL` to the new host.

## Risk

- Snapshot S3 repo needs the `repository-s3` plugin on both clusters.
- Version must match (8.12 → 8.12); do not restore across major versions.
- Test restore on a scratch index first.
