"""
Simulated Social-Media Comment Producer

Reads the Sentiment140 Kaggle dataset (1.6 M tweets) and pushes random
rows into Kafka at a configurable rate.  Use when the Reddit API is
unavailable or for demo/presentation.

Usage:
    python src/producers/simulated_producer.py
    SEND_INTERVAL=0.2 python src/producers/simulated_producer.py
"""

import csv
import json
import os
import random
import sys
import time

# Ensure project root on sys.path so `src.*` imports work from any CWD
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from src.producers.base_producer import (
    StatsTracker,
    build_record,
    get_logger,
    install_shutdown_hook,
    make_producer,
    send_to_kafka,
    shutdown_requested,
    flush_all,
)

logger = get_logger("simulated_producer", log_file="simulated_producer.log")

# =============================================================================
# CONFIGURATION
# =============================================================================
KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")
DATA_FILE = os.getenv("DATA_FILE", "data/sentiment140.csv")
SEND_INTERVAL = float(os.getenv("SEND_INTERVAL", "0.5"))
USE_AVRO = os.getenv("USE_AVRO", "0").lower() in ("1", "true", "yes")
SCHEMA_REG_URL = os.getenv("SCHEMA_REGISTRY_URL", "http://localhost:8082")

# Avro value schema (matches schemas/social_media_message.avsc)
VALUE_SCHEMA_STR = json.dumps({
    "namespace": "com.bigdata.sentiment",
    "type": "record",
    "name": "SocialMediaMessage",
    "fields": [
        {"name": "comment_id", "type": "string"},
        {"name": "author", "type": "string"},
        {"name": "body", "type": "string"},
        {"name": "created_utc", "type": "double"},
        {"name": "subreddit", "type": "string"},
    ],
})

# =============================================================================
# LOAD DATASET
# =============================================================================
try:
    logger.info("Loading %s …", DATA_FILE)
    rows: list[dict] = []
    with open(DATA_FILE, encoding="ISO-8859-1") as fh:
        reader = csv.DictReader(fh, fieldnames=["target", "id", "date", "flag", "user", "text"])
        for row in reader:
            if row.get("text", "").strip():
                rows.append(row)
    logger.info("Dataset ready: %d valid records", len(rows))
except FileNotFoundError:
    logger.error(
        "File not found: %s\n"
        "Download Sentiment140 from Kaggle:\n"
        "  https://www.kaggle.com/datasets/kazanova/sentiment140",
        DATA_FILE,
    )
    sys.exit(1)
except Exception as exc:
    logger.error("Load failed: %s", exc)
    sys.exit(1)

# =============================================================================
# KAFKA PRODUCER
# =============================================================================
producer = make_producer(
    KAFKA_BOOTSTRAP,
    use_avro=USE_AVRO,
    schema_registry_url=SCHEMA_REG_URL,
    value_schema=VALUE_SCHEMA_STR,
)
logger.info(
    "Avro=%s producer ready → %s", "yes" if USE_AVRO else "no (JSON)", KAFKA_BOOTSTRAP
)

# =============================================================================
# MAIN LOOP
# =============================================================================
def run() -> None:
    install_shutdown_hook()
    stats = StatsTracker()
    logger.info("Simulation started (interval=%.2fs, records=%d)", SEND_INTERVAL, len(rows))

    try:
        while not shutdown_requested():
            row = random.choice(rows)
            record = build_record(
                comment_id=row["id"],
                author=row["user"],
                body=row["text"],
                subreddit="simulated_twitter",
            )

            if send_to_kafka(producer, KAFKA_TOPIC, record, logger):
                stats.ok()
                body = record["body"][:70].replace("\n", " ")
                logger.info("[%d] @%s: %s", stats.sent, record["author"], body)
            else:
                stats.fail()

            stats.log_every(logger)
            time.sleep(SEND_INTERVAL)

    except Exception as exc:
        logger.error("Simulation error: %s", exc)
    finally:
        flush_all()
        stats.log_summary(logger)


if __name__ == "__main__":
    run()
