"""
Spark Structured Streaming - Real-Time Sentiment Analysis Processor

Architecture: Lambda (Speed Layer + Batch Layer)
Pipeline:     Kafka -> Spark -> HDFS (Parquet) + Elasticsearch (upsert)
Trigger:      Configurable micro-batch (default 5s, via BATCH_INTERVAL env var)

Inside Docker: kafka:29092, elasticsearch:9200
On host:       localhost:9092, localhost:9200

Usage (Docker):
    docker compose --profile submit run spark-submit

Usage (host):
    spark-submit \
        --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.3.0,\
                   org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 \
        src/processing/spark_processor.py
"""

import atexit
import logging
import os
import sys

from pyspark.ml.feature import StopWordsRemover, Tokenizer
from pyspark.sql import Row, SparkSession
from pyspark.sql.functions import col, concat_ws, from_json, udf
from pyspark.sql.types import (
    ArrayType,
    DoubleType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)

# Ensure project root on sys.path so `nlp.*` / `src.*` imports resolve in executors
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from nlp.fallback import underthesea_sentiment, vader_sentiment
from nlp.language_router import VN, detect_language
from nlp.preprocess import clean_text as _clean_text
from src.processing.nlp_client import get_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("spark_processor.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("spark_processor")

KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "kafka:29092")
KAFKA_TOPIC     = os.getenv("KAFKA_TOPIC", "social-media-topic")
HDFS_PATH       = os.getenv("HDFS_PATH", "hdfs://namenode:9000/user/hadoop/reddit_data")
CHECKPOINT_PATH = os.getenv("CHECKPOINT_PATH", "hdfs://namenode:9000/user/hadoop/checkpoints")
ES_HOST         = os.getenv("ES_HOST", "elasticsearch")
ES_PORT         = os.getenv("ES_PORT", "9200")
ES_INDEX        = os.getenv("ES_INDEX", "reddit_sentiment_index")
DLQ_TOPIC       = os.getenv("DLQ_TOPIC", "dead-letter-queue")
KAFKA_GROUP_ID  = os.getenv("KAFKA_GROUP_ID", "spark-sentiment-consumer")
DLQ_GROUP_ID    = os.getenv("DLQ_GROUP_ID", "spark-dlq-consumer")

# ES auth (Phase 6) — set ES_USERNAME/ES_PASSWORD when xpack is enabled.
ES_USERNAME = os.getenv("ES_USERNAME", "")
ES_PASSWORD = os.getenv("ES_PASSWORD", "")

# Kafka SASL auth (SECURITY-CONTRACT section 1) — enabled only when SCRAM
# credentials are set. Mechanism default SCRAM-SHA-512, protocol default
# SASL_PLAINTEXT (loopback dev); SASL_SSL for internal/TLS deployments.
KAFKA_SASL_MECHANISM = os.getenv("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512")
KAFKA_SECURITY_PROTOCOL = os.getenv("KAFKA_SECURITY_PROTOCOL", "SASL_PLAINTEXT")
KAFKA_SASL_USERNAME = os.getenv("KAFKA_SASL_USERNAME", "")
KAFKA_SASL_PASSWORD = os.getenv("KAFKA_SASL_PASSWORD", "")
KAFKA_SASL_ENABLED = bool(KAFKA_SASL_USERNAME and KAFKA_SASL_PASSWORD)

# Streaming positions (SECURITY-CONTRACT section 3 / VERIFY-REPORT P1-1).
# Run scripts/validate_kafka_offsets.py before start whenever a checkpoint
# exists or failOnDataLoss is disabled.
STARTING_OFFSETS = os.getenv("STARTING_OFFSETS", "latest")
FAIL_ON_DATA_LOSS = os.getenv("FAIL_ON_DATA_LOSS", "true").strip().lower() in ("1", "true", "yes", "on")

# Configurable batch interval (default 5 seconds)
BATCH_INTERVAL = os.getenv("BATCH_INTERVAL", "5 seconds")

logger.info("Configuration:")
logger.info("  Kafka     : %s topic=%s", KAFKA_BOOTSTRAP, KAFKA_TOPIC)
logger.info("  HDFS      : %s", HDFS_PATH)
logger.info("  ES        : %s:%s/%s", ES_HOST, ES_PORT, ES_INDEX)
logger.info("  Batch int : %s", BATCH_INTERVAL)
logger.info("  SASL      : %s (protocol=%s mechanism=%s user=%s)",
            "enabled" if KAFKA_SASL_ENABLED else "disabled",
            KAFKA_SECURITY_PROTOCOL, KAFKA_SASL_MECHANISM, KAFKA_SASL_USERNAME or "-")
logger.info("  Stream    : startingOffsets=%s failOnDataLoss=%s",
            STARTING_OFFSETS, FAIL_ON_DATA_LOSS)

# ---------------------------------------------------------------------------
# Shared module state (assigned inside main(); read by helper functions)
# ---------------------------------------------------------------------------
_spark = None
_active_query = None
_dlq_query = None


def _shutdown():
    """Graceful shutdown: stop both streaming queries and release Spark session."""
    if _active_query and _active_query.isActive:
        logger.info("Shutdown signal received - stopping main query")
        _active_query.stop()
    if _dlq_query and _dlq_query.isActive:
        logger.info("Shutdown signal received - stopping DLQ query")
        _dlq_query.stop()
    if _spark is not None:
        logger.info("Streaming queries stopped")
        _spark.stop()


# ---------------------------------------------------------------------------
# Input schema (matches src/producers/base_producer.build_record + collected_at)
# ---------------------------------------------------------------------------
schema = StructType([
    StructField("comment_id",  StringType(), True),
    StructField("author",      StringType(), True),
    StructField("body",        StringType(), True),
    StructField("created_utc", DoubleType(), True),
    StructField("subreddit",   StringType(), True),
    StructField("collected_at", StringType(), True),
    # Optional source-article URL (crawl records only; plain social posts
    # omit it → from_json yields null, ES mapping auto-creates the field).
    StructField("url",         StringType(), True),
])

# Schema of the scored output DataFrame (final_df + sentiment columns).
# Built statically so `_score_partition`'s mapPartitions RDD can be
# materialized with an explicit schema — calling toDF() without one makes
# Spark sample up to 100 rows to infer types, which fails on a 1-row batch
# ("Some of types cannot be determined by the first 100 rows") and crashed
# the whole streaming query (14/09-23/09 downtime).
# NOTE: StructType.add() mutates the receiver IN PLACE, and StructType(fields)
# ALIASES the passed list (see pyspark source: `self.fields = fields`), so wrap
# in a fresh list — mutating the module-level parse schema would make
# from_json() emit raw_words/filtered_words/sentiment_* columns and
# Tokenizer would crash with "Output column raw_words already exists".
_scored_schema = StructType(schema.fields[:]) \
                       .add("cleaned_body", StringType(), True) \
                       .add("timestamp", TimestampType(), True) \
                       .add("raw_words", ArrayType(StringType(), True), True) \
                       .add("filtered_words", ArrayType(StringType(), True), True) \
                       .add("word_cloud_text", StringType(), True) \
                       .add("sentiment_score", DoubleType(), True) \
                       .add("sentiment_label", StringType(), True) \
                       .add("language", StringType(), True)


# ---------------------------------------------------------------------------
# Sentiment scoring via NLP microservice (batched mapPartitions + local fallback)
# ---------------------------------------------------------------------------

# UDF wrapper so Spark executors can call the shared cleaner (DRY with FastAPI).
_clean_udf = udf(lambda t: _clean_text(t or ""), StringType())


def _score_partition(iterator):
    """mapPartitions iterator: batch-call the NLP service per partition.

    Called from inside ``foreachBatch``, where the batch DataFrame is a plain
    (non-streaming) DataFrame, so an RDD conversion is legal. Emits ``Row``
    objects with the input columns plus ``sentiment_score``,
    ``sentiment_label`` and ``language``. Falls back to VADER/underthesea
    inside ``NlpBatchClient`` when the service is unreachable, so a dead NLP
    endpoint can never stall a batch.

    Pure-Python (no pandas) so it runs on minimal executor images.
    """
    client = get_client()
    rows = list(iterator)
    if not rows:
        return

    texts = [r["cleaned_body"] if isinstance(r["cleaned_body"], str) else "" for r in rows]
    try:
        scored = client.predict(texts)
    except Exception as exc:
        logger.error("NLP batch scoring failed: %s", exc)
        scored = []
        for t in texts:
            lang = "vn" if detect_language(t) == VN else "en"
            if lang == "vn":
                scored.append({"score": underthesea_sentiment(t)["score"], "label": underthesea_sentiment(t)["label"], "language": "vn"})
            else:
                scored.append({"score": vader_sentiment(t)["score"], "label": vader_sentiment(t)["label"], "language": "en"})

    for r, s in zip(rows, scored):
        yield Row(**r.asDict(), sentiment_score=s["score"], sentiment_label=s["label"], language=s["language"])


# ---------------------------------------------------------------------------
# Memory usage helper
# ---------------------------------------------------------------------------
def _get_memory_mb() -> float:
    """Return current process RSS in MB, best-effort.

    Tries psutil first (richer info), falls back to /proc/self/status
    on Linux, and ultimately returns 0.0 if unavailable.
    """
    try:
        import psutil
        proc = psutil.Process()
        mem = proc.memory_info()
        return mem.rss / (1024 * 1024)
    except ImportError:
        pass
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss_kb = int(line.split()[1])
                    return rss_kb / 1024
    except Exception:
        pass
    return 0.0


# ---------------------------------------------------------------------------
# Batch-accumulated metrics
# ---------------------------------------------------------------------------
_records_per_batch = 0
_total_records = 0
_batch_count = 0


def write_batch(batch_df, batch_id):
    """ForeachBatch writer: HDFS (Parquet) + Elasticsearch (upsert).

    Includes:
      - records_per_batch counter
      - Cumulative total and per-batch-average metrics
      - Memory usage (RSS) logging per batch
    """
    global _records_per_batch, _total_records, _batch_count

    if not batch_df.head(1):
        logger.debug("Batch %d: empty, skipping", batch_id)
        return

    batch_df.cache()
    try:
        record_count = batch_df.count()
    except Exception:
        record_count = -1

    # Update metrics
    _records_per_batch = record_count
    _total_records += max(record_count, 0)
    _batch_count += 1
    mem_mb = _get_memory_mb()
    batch_avg = _total_records // max(_batch_count, 1)

    logger.info(
        "Batch %d: %d records | total=%d avg=%d rss=%.0fMB",
        batch_id,
        record_count,
        _total_records,
        batch_avg,
        mem_mb,
    )

    # --- HDFS cold storage (Parquet) ---
    try:
        (
            batch_df.coalesce(1)
            .write
            .mode("append")
            .parquet(HDFS_PATH)
        )
        logger.info("Batch %d: HDFS write OK (%d rows)", batch_id, record_count)
    except Exception as exc:
        logger.error("Batch %d: HDFS write FAILED - %s", batch_id, exc)

    # --- Elasticsearch hot storage (upsert) ---
    try:
        es_writer = (
            batch_df.write
            .format("org.elasticsearch.spark.sql")
            .option("es.nodes", ES_HOST)
            .option("es.port", ES_PORT)
            .option("es.resource", ES_INDEX)
            .option("es.mapping.id", "comment_id")
            .option("es.write.operation", "upsert")
            .option("es.index.auto.create", "true")
            .option("es.batch.size.entries", "1000")
            .option("es.batch.size.bytes", "5mb")
        )
        if ES_USERNAME and ES_PASSWORD:
            es_writer = es_writer \
                .option("es.net.http.auth.user", ES_USERNAME) \
                .option("es.net.http.auth.pass", ES_PASSWORD) \
                .option("es.net.ssl.cert.allow.self.signed", "true")
        es_writer.mode("append").save()
        logger.info("Batch %d: ES write OK (%d rows)", batch_id, record_count)
    except Exception as exc:
        logger.error("Batch %d: ES write FAILED - %s", batch_id, exc)
    finally:
        batch_df.unpersist()


# ---------------------------------------------------------------------------
# Dead-letter queue: route invalid records back to Kafka
# ---------------------------------------------------------------------------
def write_dlq_batch(batch_df, batch_id):
    if not batch_df.head(1):
        return
    try:
        count = batch_df.count()
        logger.warning(
            "DLQ Batch %d: %d invalid records -> topic '%s'",
            batch_id, count, DLQ_TOPIC,
        )
        dlq_writer = (
            batch_df
            .selectExpr(
                "CAST(comment_id AS STRING) AS key",
                "to_json(struct(*)) AS value"
            )
            .write
            .format("kafka")
            .option("kafka.bootstrap.servers", KAFKA_BOOTSTRAP)
            .option("topic", DLQ_TOPIC)
        )
        if KAFKA_SASL_ENABLED:
            dlq_writer = dlq_writer.options(**kafka_sasl_options())
        dlq_writer.save()
        logger.info("DLQ Batch %d: write OK (%d rows)", batch_id, count)
    except Exception as exc:
        logger.error("DLQ Batch %d: write FAILED - %s", batch_id, exc)


# ---------------------------------------------------------------------------
# Kafka SASL client options (shared by source reader and DLQ writer)
# ---------------------------------------------------------------------------
def kafka_sasl_options() -> dict:
    """Return Kafka client options for SASL auth; {} when SASL is disabled.

    Applied to BOTH the source reader and the DLQ Kafka writer so both the
    main pipeline and the retry path authenticate identically. Passing an
    empty dict to .options()/.option() is a no-op.
    """
    if not KAFKA_SASL_ENABLED:
        return {}
    return {
        "kafka.security.protocol": KAFKA_SECURITY_PROTOCOL,
        "kafka.sasl.mechanism": KAFKA_SASL_MECHANISM,
        "kafka.sasl.jaas.config": (
            "org.apache.kafka.common.security.scram.ScramLoginModule required "
            f'username="{KAFKA_SASL_USERNAME}" password="{KAFKA_SASL_PASSWORD}";'
        ),
    }


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------
def main():
    global _spark, _active_query, _dlq_query

    os.environ["PYSPARK_SUBMIT_ARGS"] = (
        "--packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.3.0,"
        "org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 "
        "pyspark-shell"
    )

    _spark = (
        SparkSession.builder
        .appName("RedditSentimentBigData")
        .config("spark.driver.memory", "2g")
        .config("spark.executor.memory", "2g")
        .config("spark.serializer", "org.apache.spark.serializer.KryoSerializer")
        .config("spark.sql.adaptive.enabled", "true")
        .config("spark.sql.adaptive.coalescePartitions.enabled", "true")
        .config("spark.sql.shuffle.partitions", "20")
        .config("spark.sql.streaming.schemaInference", "false")
        .getOrCreate()
    )
    _spark.sparkContext.setLogLevel("WARN")
    logger.info("Spark Session created")
    atexit.register(_shutdown)

    # ---------------------------------------------------------------------------
    # Kafka source with graceful consumer rebalance configuration
    # ---------------------------------------------------------------------------
    def _kafka_source(group_id: str):
        """ReadStream for a Kafka topic with its own consumer group."""
        return (
            _spark.readStream
            .format("kafka")
            .option("kafka.bootstrap.servers", KAFKA_BOOTSTRAP)
            .option("subscribe", KAFKA_TOPIC)
            .option("startingOffsets", STARTING_OFFSETS)
            .option("failOnDataLoss", str(FAIL_ON_DATA_LOSS).lower())
            .option("kafka.group.id", group_id)
            # SASL auth when KAFKA_SASL_USERNAME/PASSWORD are set
            .options(**kafka_sasl_options())
            # Graceful rebalance: allow 45s for a consumer to join before rebalancing
            .option("kafka.session.timeout.ms", "45000")
            # Heartbeat every 15s to keep session alive
            .option("kafka.heartbeat.interval.ms", "15000")
            # Max 2 min between polls before consumer is considered dead
            .option("kafka.max.poll.interval.ms", "120000")
            # Refresh metadata every 60s to detect new partitions/brokers
            .option("kafka.metadata.max.age.ms", "60000")
            .load()
        )

    kafka_df = _kafka_source(KAFKA_GROUP_ID)
    dlq_source_df = _kafka_source(DLQ_GROUP_ID)
    logger.info(
        "Kafka stream source registered (startingOffsets=%s failOnDataLoss=%s "
        "sasl=%s rebalance timeout=45s, groups=%s/%s)",
        STARTING_OFFSETS, FAIL_ON_DATA_LOSS, KAFKA_SASL_ENABLED,
        KAFKA_GROUP_ID, DLQ_GROUP_ID,
    )

    # ---------------------------------------------------------------------------
    # Parsing & validation
    # ---------------------------------------------------------------------------
    parsed_df = (
        kafka_df
        .selectExpr("CAST(value AS STRING) AS json_data")
        .select(from_json(col("json_data"), schema).alias("data"))
        .select("data.*")
    )

    validated_df = (
        parsed_df
        .filter(col("comment_id").isNotNull())
        .filter(col("body").isNotNull())
        .filter(col("body") != "")
        .filter(col("created_utc").isNotNull())
    )
    logger.info("Input records validated")

    invalid_df = (
        dlq_source_df
        .selectExpr("CAST(value AS STRING) AS json_data")
        .select(from_json(col("json_data"), schema).alias("data"))
        .select("data.*")
        .filter(
            col("comment_id").isNull() |
            col("body").isNull() |
            (col("body") == "") |
            col("created_utc").isNull()
        )
    )
    logger.info("DLQ filter configured for invalid records (group=%s)", DLQ_GROUP_ID)

    # ---------------------------------------------------------------------------
    # Text cleaning pipeline (uses shared nlp.preprocess cleaner — DRY with FastAPI)
    # ---------------------------------------------------------------------------
    cleaned_df = (
        validated_df
        .withColumn("cleaned_body", _clean_udf(col("body")))
        .withColumn("timestamp", col("created_utc").cast(TimestampType()))
        .filter(col("cleaned_body") != "")
    )
    logger.info("Text cleaning complete (shared nlp.preprocess)")

    tokenized_df = Tokenizer(inputCol="cleaned_body", outputCol="raw_words").transform(cleaned_df)
    filtered_df  = StopWordsRemover(inputCol="raw_words", outputCol="filtered_words").transform(tokenized_df)
    final_df = filtered_df.withColumn("word_cloud_text", concat_ws(" ", col("filtered_words")))
    logger.info("Tokenization complete")

    # ---------------------------------------------------------------------------
    # Main streaming query (sentiment analysis)
    # ---------------------------------------------------------------------------
    logger.info("Starting Structured Streaming query (trigger=%s)", BATCH_INTERVAL)

    def _score_and_write(batch_df, batch_id):
        """foreachBatch: score via mapPartitions, then HDFS + ES (shared sink)."""
        batch_df.cache()
        try:
            if not batch_df.head(1):
                logger.debug("Batch %d: empty, skipping", batch_id)
                return

            record_count = batch_df.count()

            # Update metrics
            global _records_per_batch, _total_records, _batch_count
            _records_per_batch = record_count
            _total_records += max(record_count, 0)
            _batch_count += 1
            mem_mb = _get_memory_mb()
            batch_avg = _total_records // max(_batch_count, 1)

            logger.info(
                "Batch %d: %d records | total=%d avg=%d rss=%.0fMB",
                batch_id,
                record_count,
                _total_records,
                batch_avg,
                mem_mb,
            )

            scored = batch_df.rdd.mapPartitions(_score_partition).toDF(_scored_schema)
            write_batch(scored, batch_id)
        finally:
            batch_df.unpersist()

    _active_query = (
        final_df.writeStream
        .foreachBatch(_score_and_write)
        .option("checkpointLocation", CHECKPOINT_PATH)
        .trigger(processingTime=BATCH_INTERVAL)
        .queryName("sentiment_analysis")
        .start()
    )
    logger.info("Main query ID: %s | trigger=%s", _active_query.id, BATCH_INTERVAL)

    # ---------------------------------------------------------------------------
    # Dead-letter queue stream
    # ---------------------------------------------------------------------------
    _dlq_query = (
        invalid_df.writeStream
        .foreachBatch(write_dlq_batch)
        .option("checkpointLocation", CHECKPOINT_PATH + "/dlq")
        .trigger(processingTime="10 seconds")
        .queryName("dead_letter_queue")
        .start()
    )
    logger.info("DLQ Query ID: %s", _dlq_query.id)

    # ---------------------------------------------------------------------------
    # Await termination with graceful shutdown on SIGINT/SIGTERM
    # ---------------------------------------------------------------------------
    logger.info("Awaiting termination (Ctrl+C to stop)")
    try:
        _spark.streams.awaitAnyTermination()
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received, initiating graceful shutdown")
        _shutdown()
    except Exception as exc:
        logger.error("Stream terminated unexpectedly: %s", exc)
        _shutdown()


if __name__ == "__main__":
    main()
