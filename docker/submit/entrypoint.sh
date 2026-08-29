#!/bin/bash
set -euo pipefail

MASTER_URL="${SPARK_MASTER_URL:-spark://spark-master:7077}"
APP_PATH="/app/src/processing/spark_processor.py"

echo "==> Waiting for Spark master at ${MASTER_URL} ..."
for i in $(seq 1 30); do
    if /spark/bin/spark-submit --master "${MASTER_URL}" --version >/dev/null 2>&1; then
        echo "==> Spark master is ready"
        break
    fi
    if [ "$i" -eq 30 ]; then
        echo "==> Spark master not ready after 60s, continuing anyway"
    fi
    sleep 2
done

NLP_ENDPOINT="${NLP_ENDPOINT:-http://sentiment-service:8000}"

echo "==> Submitting streaming job ..."
exec /spark/bin/spark-submit \
    --master "${MASTER_URL}" \
    --deploy-mode client \
    --driver-memory 2g \
    --executor-memory 2g \
    --conf spark.sql.shuffle.partitions=20 \
    --conf spark.sql.adaptive.enabled=true \
    --conf spark.sql.adaptive.coalescePartitions.enabled=true \
    --conf spark.executorEnv.NLP_ENDPOINT="${NLP_ENDPOINT}" \
    --conf spark.executorEnv.NLP_BATCH_SIZE="${NLP_BATCH_SIZE:-100}" \
    --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.4.1,\
org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 \
    "${APP_PATH}"
