# =============================================================================
# Custom Spark Image with VADER Sentiment + PyArrow
# =============================================================================
# Based on: bde2020/spark-worker:3.3.0-hadoop3.3 (Alpine Linux)
# Installs: vaderSentiment, pandas, pyarrow, kafka-python
# =============================================================================

FROM bde2020/spark-worker:3.3.0-hadoop3.3

USER root

# --- System dependencies (needed to compile numpy/pandas wheels) ---------------
RUN apk add --no-cache \
        py3-pip py3-setuptools \
        gcc g++ musl-dev python3-dev \
        gfortran openblas-dev \
    && pip3 install --no-cache-dir --upgrade pip setuptools wheel

# --- Python packages -----------------------------------------------------------
COPY requirements.txt /tmp/requirements.txt
RUN MAKEFLAGS="-j$(nproc)" pip3 install --no-cache-dir -r /tmp/requirements.txt

# --- Cleanup build tools to keep image small -----------------------------------
RUN apk del gcc g++ musl-dev python3-dev gfortran openblas-dev \
    && rm -rf /root/.cache /tmp/*

USER ${SPARK_UID:-185}
