"""
Spark Structured Streaming - Real-Time Sentiment Analysis Processor

Thin wrapper that imports the canonical implementation from src/processing/.
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from src.processing.spark_processor import (
    spark, logger, _active_query, _dlq_query,
    scored_df, invalid_df, write_batch, write_dlq_batch,
)

if __name__ == "__main__":
    logger.info("Starting via root wrapper - delegating to src/processing/spark_processor.py")
    _active_query = (
        scored_df.writeStream
        .foreachBatch(write_batch)
        .option("checkpointLocation", os.getenv("CHECKPOINT_PATH", "hdfs://namenode:9000/user/hadoop/checkpoints"))
        .trigger(processingTime="5 seconds")
        .queryName("sentiment_analysis")
        .start()
    )
    _dlq_query = (
        invalid_df.writeStream
        .foreachBatch(write_dlq_batch)
        .option("checkpointLocation", os.getenv("CHECKPOINT_PATH", "hdfs://namenode:9000/user/hadoop/checkpoints") + "/dlq")
        .trigger(processingTime="10 seconds")
        .queryName("dead_letter_queue")
        .start()
    )
    spark.streams.awaitAnyTermination()
