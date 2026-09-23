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

# pyspark.ml.feature imports numpy at module load; the bde2020 submit image
# ships without it (Alpine 3.10, Python 3.7). The Alpine py3-numpy apk
# package (1.16.4) is the ONLY working numpy here: pip cannot install it
# (pip defaults to Python 2.7; pip3 has no py3.7 wheels for musl and no
# local C toolchain for source builds). Keep apk; never remove py3-numpy
# by installing other apk python packages (they drop it as a dependency).
if ! python3 -c "import numpy" >/dev/null 2>&1; then
    echo "==> Installing numpy via apk (py3-numpy 1.16.4, Alpine py3.7) ..."
    apk add --no-cache py3-numpy >/dev/null 2>&1 \
        || echo "WARN: apk numpy install failed — pyspark.ml may be unavailable"
fi

echo "==> Submitting streaming job ..."
exec /spark/bin/spark-submit \
    --master "${MASTER_URL}" \
    --deploy-mode client \
    --driver-memory 2g \
    --executor-memory 2g \
    --py-files /app/app_deps.zip \
    --conf spark.sql.shuffle.partitions=20 \
    --conf spark.sql.adaptive.enabled=true \
    --conf spark.sql.adaptive.coalescePartitions.enabled=true \
    --conf spark.driverEnv.PYTHONPATH=/app \
    --conf spark.executorEnv.PYTHONPATH=/app \
    --conf spark.executorEnv.NLP_ENDPOINT="${NLP_ENDPOINT}" \
    --conf spark.executorEnv.NLP_BATCH_SIZE="${NLP_BATCH_SIZE:-100}" \
    --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.3.0,\
org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 \
    "${APP_PATH}"
