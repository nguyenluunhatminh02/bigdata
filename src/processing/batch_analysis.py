"""
Batch Analysis Job – reads Parquet from HDFS, computes aggregates,
writes insights back to Elasticsearch for historical dashboards.

Run manually with:
    spark-submit --master spark://localhost:7077 \\
        --packages org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 \\
        src/processing/batch_analysis.py

Environment:
    HDFS_PATH     – HDFS Parquet root  (default hdfs://namenode:9000/user/hadoop/reddit_data)
    ES_HOST       – Elasticsearch host (default elasticsearch)
    ES_PORT       – Elasticsearch port (default 9200)
    ES_RESOURCE   – Target index       (default sentiment_insights_daily)
"""

import os
from pyspark.sql import SparkSession
from pyspark.sql.functions import col, count, avg, when, to_date, desc, array_join

HDFS_PATH   = os.getenv("HDFS_PATH", "hdfs://namenode:9000/user/hadoop/reddit_data")
ES_HOST     = os.getenv("ES_HOST", "elasticsearch")
ES_PORT     = os.getenv("ES_PORT", "9200")
ES_RESOURCE = os.getenv("ES_RESOURCE", "sentiment_insights_daily")

spark = SparkSession.builder \
    .appName("SentimentBatchAnalysis") \
    .config("spark.sql.adaptive.enabled", "true") \
    .config("spark.sql.adaptive.coalescePartitions.enabled", "true") \
    .getOrCreate()

spark.sparkContext.setLogLevel("WARN")

# ---------------------------------------------------------------------------
# 1. Read all Parquet data from HDFS
# ---------------------------------------------------------------------------
print(f"[Batch] Reading Parquet from {HDFS_PATH} …")
df = spark.read.parquet(HDFS_PATH)
total = df.count()
print(f"[Batch] Loaded {total:,} records")

# ---------------------------------------------------------------------------
# 2. Daily sentiment aggregates
# ---------------------------------------------------------------------------
daily_stats = df \
    .withColumn("date", to_date("timestamp")) \
    .groupBy("date") \
    .agg(
        count("*").alias("total_comments"),
        avg("sentiment_score").alias("avg_sentiment"),
        avg(when(col("sentiment_label") == "POSITIVE", 1).otherwise(0)).alias("positive_ratio"),
        avg(when(col("sentiment_label") == "NEGATIVE", 1).otherwise(0)).alias("negative_ratio"),
        avg(when(col("sentiment_label") == "NEUTRAL", 1).otherwise(0)).alias("neutral_ratio"),
    ) \
    .orderBy("date")

daily_stats.show(10, truncate=False)
print(f"[Batch] Daily stats: {daily_stats.count()} days")

# ---------------------------------------------------------------------------
# 3. Top keywords per day (from filtered_words array)
# ---------------------------------------------------------------------------
keywords = df \
    .withColumn("date", to_date("timestamp")) \
    .select("date", "filtered_words") \
    .groupBy("date") \
    .agg(array_join("filtered_words", " ").alias("all_words"))

print(f"[Batch] Keywords prepared for {keywords.count()} days")

# ---------------------------------------------------------------------------
# 4. Write results to Elasticsearch
# ---------------------------------------------------------------------------
print(f"[Batch] Writing to Elasticsearch index {ES_RESOURCE} …")

daily_stats.write \
    .format("org.elasticsearch.spark.sql") \
    .option("es.nodes", ES_HOST) \
    .option("es.port", ES_PORT) \
    .option("es.resource", ES_RESOURCE) \
    .option("es.mapping.id", "date") \
    .option("es.write.operation", "upsert") \
    .option("es.index.auto.create", "true") \
    .mode("append") \
    .save()

print(f"[Batch] Done – written {daily_stats.count()} daily records to {ES_RESOURCE}")
spark.stop()
