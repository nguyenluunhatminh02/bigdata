#!/bin/bash
# =============================================================================
# Batch Processing Job Runner
# Runs daily batch analysis and ML training pipeline via spark-submit.
# =============================================================================
# Usage:
#   bash scripts/run_batch_jobs.sh                          # default Spark master
#   SPARK_MASTER=spark://spark-master:7077 bash scripts/run_batch_jobs.sh
#
# Environment:
#   SPARK_MASTER  – Spark master URL (default: spark://localhost:7077)
# =============================================================================

set -euo pipefail

SPARK_MASTER="${SPARK_MASTER:-spark://localhost:7077}"
PACKAGES="org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0"

echo "========================================================================"
echo "  Batch Processing Jobs"
echo "  Master: ${SPARK_MASTER}"
echo "  Date:   $(date '+%Y-%m-%d %H:%M:%S')"
echo "========================================================================"

# -----------------------------------------------------------------------------
# 1. Daily Batch Analysis
# -----------------------------------------------------------------------------
echo ""
echo "=== [1/2] Running Daily Batch Analysis ==="
spark-submit --master "${SPARK_MASTER}" --packages "${PACKAGES}" \
    src/processing/batch_analysis.py
echo "[1/2] Batch analysis complete"

# -----------------------------------------------------------------------------
# 2. ML Training Pipeline
# -----------------------------------------------------------------------------
echo ""
echo "=== [2/2] Running ML Training Pipeline ==="
spark-submit --master "${SPARK_MASTER}" \
    src/processing/ml_train_pipeline.py
echo "[2/2] ML training pipeline complete"

# -----------------------------------------------------------------------------
# 3. Summary
# -----------------------------------------------------------------------------
echo ""
echo "========================================================================"
echo "  All Batch Jobs Complete"
echo "  Finished at: $(date '+%Y-%m-%d %H:%M:%S')"
echo "========================================================================"
