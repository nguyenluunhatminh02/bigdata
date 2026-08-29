#!/usr/bin/env python3
"""
Validate Kafka topic head offsets against a Spark checkpoint offset export.

Runs BEFORE starting spark-streaming (SECURITY-CONTRACT section 3,
VERIFY-REPORT P1-1): compares each partition's topic head offset (next offset
to be produced, i.e. the "head") with the COMMITTED offset from a Spark
checkpoint, and WARNs / FAILs when the gap exceeds the configured thresholds.
This is the primary mitigation for SPARK-49878 (silent wrong offsets written
to checkpoints) and for silent data loss while failOnDataLoss is false.

Usage:
    # No checkpoint (INFO mode): report topic head offsets only.
    python scripts/validate_kafka_offsets.py

    # Validate against an exported checkpoint-json:
    #   {"social-media-topic-0": 12345, "social-media-topic-1": 23456}
    python scripts/validate_kafka_offsets.py \\
        --checkpoint-json /tmp/checkpoint.json \\
        --warn-threshold 100 --fail-threshold 10000

Environment:
    KAFKA_SERVERS            comma-separated broker list (required)
    KAFKA_TOPIC              topic to validate (default social-media-topic)
    KAFKA_SECURITY_PROTOCOL  default SASL_PLAINTEXT (no-op when creds unset)
    KAFKA_SASL_MECHANISM     default SCRAM-SHA-512 (SECURITY-CONTRACT 1.2)
    KAFKA_SASL_USERNAME      SCRAM user (e.g. client)
    KAFKA_SASL_PASSWORD      SCRAM password

Exit codes:
    0  OK — gaps within thresholds (or INFO: no checkpoint, head reported)
    1  WARN — gap > warn threshold (or checkpoint offset ahead of head)
    2  FAIL — gap > fail threshold, invalid checkpoint, or cluster error

Notes:
    - Standalone script: uses kafka-python only (kafka-python>=2.0,<3 in
      pyproject.toml) — no pyspark required.
    - Checkpoints typically live on HDFS; export the offsets to a local JSON
      file first. This script does NOT attempt to read HDFS.
    - SASL is only engaged when KAFKA_SASL_USERNAME / KAFKA_SASL_PASSWORD are
      set; otherwise the script connects with the default plaintext protocol
      (local dev bootstrap).
"""

import argparse
import json
import logging
import os
import sys
import time

from kafka import KafkaConsumer
from kafka.errors import KafkaError, NoBrokersAvailable

logger = logging.getLogger("validate_kafka_offsets")

TOPIC_DEFAULT = "social-media-topic"


# ---------------------------------------------------------------------------
# Logging to stdout (robust for cron / CI)
# ---------------------------------------------------------------------------
def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Kafka consumer options (SASL only when credentials are provided)
# ---------------------------------------------------------------------------
def kafka_client_options() -> dict:
    """kafka-python consumer kwargs; SASL only when creds are set."""
    username = os.getenv("KAFKA_SASL_USERNAME", "")
    password = os.getenv("KAFKA_SASL_PASSWORD", "")
    if not (username and password):
        logger.info("Kafka SASL disabled (no KAFKA_SASL_USERNAME/PASSWORD) — plaintext")
        return {}
    mechanism = os.getenv("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512")
    logger.info(
        "Kafka SASL enabled: protocol=%s mechanism=%s user=%s",
        os.getenv("KAFKA_SECURITY_PROTOCOL", "SASL_PLAINTEXT"),
        mechanism,
        username,
    )
    return {
        "security_protocol": os.getenv("KAFKA_SECURITY_PROTOCOL", "SASL_PLAINTEXT"),
        "sasl_mechanism": mechanism,
        # kafka-python uses the same *_plain_* kwargs for every mechanism.
        "sasl_plain_username": username,
        "sasl_plain_password": password,
    }


# ---------------------------------------------------------------------------
# Checkpoint loading
# ---------------------------------------------------------------------------
def load_checkpoint(path: str) -> dict:
    """Load {"topic-partition": offset} JSON into {partition: int offset}.

    Raises ValueError with a clear message on malformed files.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        raise ValueError(f"Checkpoint file not found: {path}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"Checkpoint file is not valid JSON: {path} ({exc})")

    if not isinstance(raw, dict):
        raise ValueError(
            "Checkpoint file must be a JSON object like "
            '{"topic-partition": offset}, got ' + type(raw).__name__
        )
    checkpoint: dict = {}
    for key, value in raw.items():
        try:
            checkpoint[str(key)] = int(value)
        except (TypeError, ValueError):
            raise ValueError(
                f"Checkpoint entry {key!r} has non-integer offset {value!r}"
            )
    return checkpoint


# ---------------------------------------------------------------------------
# Read topic head offsets (with retries)
# ---------------------------------------------------------------------------
def collect_head_offsets(
    brokers: str, topic: str, opts: dict, max_attempts: int, backoff: float
) -> tuple:
    """Return (head_offsets, partitions) for *topic*.

    head_offsets: {partition: next_offset} via consumer.end_offsets (linear
    seek, no group assignment). Returns ({}, set()) for an existing-but-empty
    topic. Raises ValueError when the topic does not exist at all.
    """
    consumer = None
    last_exc: Exception = NoBrokersAvailable("no brokers in bootstrap list")
    for attempt in range(1, max_attempts + 1):
        try:
            consumer = KafkaConsumer(
                bootstrap_servers=brokers,
                request_timeout_ms=30000,
                **opts,
            )
            # Force metadata fetch: raises if all brokers unreachable.
            known_topics = consumer.topics()
            if topic not in known_topics:
                raise ValueError(
                    f"Topic '{topic}' does not exist on cluster "
                    f"(known topics: {sorted(known_topics)[:10]}{'…' if len(known_topics) > 10 else ''})"
                )
            partitions = consumer.partitions_for_topic(topic) or set()
            if not partitions:
                return {}, set()
            head = {
                p: int(offset)
                for p, offset in consumer.end_offsets(partitions).items()
            }
            logger.info(
                "Topic '%s' head offsets (partition -> next offset): %s",
                topic,
                {str(p): head[p] for p in sorted(head)},
            )
            return head, partitions
        except ValueError:
            # Deterministic (topic missing / bad input) — do not retry.
            raise
        except KafkaError as exc:
            last_exc = exc
            logger.warning(
                "Attempt %d/%d to reach Kafka failed: %s",
                attempt, max_attempts, exc,
            )
        finally:
            if consumer is not None:
                try:
                    consumer.close()
                except Exception:
                    pass
        if attempt < max_attempts:
            time.sleep(backoff)
    raise last_exc


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
def evaluate(
    topic: str,
    partitions: set,
    head: dict,
    checkpoint: dict | None,
    warn_threshold: int,
    fail_threshold: int,
) -> int:
    """Compare checkpoint offsets vs head; print report; return exit code."""
    if not partitions:
        if checkpoint is None:
            # Contract: topic empty + no checkpoint -> INFO, not an error.
            logger.info(
                "RESULT: INFO — topic '%s' is empty and no checkpoint provided",
                topic,
            )
            return 0
        logger.warning(
            "Topic '%s' is empty but a checkpoint exists — every offset is "
            "beyond retention/head; data-loss window cannot be ruled out",
            topic,
        )
        return 1

    if checkpoint is None:
        logger.info(
            "RESULT: INFO — no checkpoint file; head offsets reported above "
            "(run with --checkpoint-json to detect gaps)"
        )
        return 0

    any_fail = False
    any_warn = False
    prefix = f"{topic}-"
    per_topic = {
        int(key[len(prefix):]): off
        for key, off in checkpoint.items()
        if key.startswith(prefix) and key[len(prefix):].isdigit()
    }
    # Checkpoint entries for *other* topics are tolerated but reported.
    others = [k for k in checkpoint if not (k.startswith(prefix) and k[len(prefix):].isdigit())]
    if others:
        logger.warning("Checkpoint contains %d key(s) outside topic '%s' — ignored: %s",
                       len(others), topic, ", ".join(sorted(others)[:5]))

    for p in sorted(partitions):
        cp = per_topic.get(p)
        h = head[p]
        if cp is None:
            logger.info(
                "Partition %d: head=%d — NO checkpoint offset (new partition or "
                "export missing it); reading is governed by startingOffsets",
                p, h,
            )
            continue
        if cp > h:
            any_warn = True
            logger.warning(
                "Partition %d: checkpoint offset %d is AHEAD of head %d — "
                "signals offset corruption (SPARK-49878) or topic recreated",
                p, cp, h,
            )
            continue
        gap = h - cp
        state = "OK"
        if gap > fail_threshold:
            state, any_fail = "FAIL", True
        elif gap > warn_threshold:
            state, any_warn = "WARN", True
        logger.info(
            "Partition %d: head=%d checkpoint=%d gap=%d -> %s",
            p, h, cp, gap, state,
        )

    # Partitions present in checkpoint but not on the topic (recreated topic).
    missing = sorted(set(per_topic) - set(partitions))
    if missing:
        any_warn = True
        logger.warning(
            "Checkpoint references %d partition(s) absent from the topic: %s",
            len(missing), missing,
        )

    if any_fail:
        logger.error(
            "RESULT: FAIL — data-loss gap exceeds fail threshold (%d records) "
            "on topic '%s'; do NOT start the stream before investigating",
            fail_threshold, topic,
        )
        return 2
    if any_warn:
        logger.warning(
            "RESULT: WARN — gaps exceed warn threshold (%d records) on topic '%s'",
            warn_threshold, topic,
        )
        return 1
    logger.info("RESULT: OK — topic '%s' checkpoint offsets are within thresholds", topic)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list | None = None) -> int:
    setup_logging()
    parser = argparse.ArgumentParser(
        description=(
            "Validate Kafka head offsets vs a Spark checkpoint export "
            "(SECURITY-CONTRACT section 3)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Env: KAFKA_SERVERS (required), KAFKA_TOPIC, KAFKA_SECURITY_PROTOCOL, "
            "KAFKA_SASL_MECHANISM, KAFKA_SASL_USERNAME, KAFKA_SASL_PASSWORD.\n"
            "Exit codes: 0=OK/INFO, 1=WARN, 2=FAIL/error."
        ),
    )
    parser.add_argument(
        "--brokers",
        default=os.getenv("KAFKA_SERVERS", ""),
        help="Kafka bootstrap servers (default: $KAFKA_SERVERS)",
    )
    parser.add_argument(
        "--topic",
        default=os.getenv("KAFKA_TOPIC", TOPIC_DEFAULT),
        help=f"Topic to validate (default: $KAFKA_TOPIC or {TOPIC_DEFAULT})",
    )
    parser.add_argument(
        "--checkpoint-json",
        default="",
        help='Path to exported checkpoint offsets {"topic-partition": offset}',
    )
    parser.add_argument(
        "--warn-threshold",
        type=int,
        default=int(os.getenv("VALIDATE_WARN_THRESHOLD", "100")),
        help="Gap in records that triggers WARN (default: 100)",
    )
    parser.add_argument(
        "--fail-threshold",
        type=int,
        default=int(os.getenv("VALIDATE_FAIL_THRESHOLD", "10000")),
        help="Gap in records that triggers FAIL (default: 10000)",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=int(os.getenv("VALIDATE_MAX_ATTEMPTS", "5")),
        help="Connection/metadata retry attempts (default: 5)",
    )
    parser.add_argument(
        "--retry-backoff",
        type=float,
        default=float(os.getenv("VALIDATE_RETRY_BACKOFF", "5")),
        help="Seconds between retries (default: 5)",
    )
    args = parser.parse_args(argv)

    if not args.brokers:
        logger.error("KAFKA_SERVERS (or --brokers) is required")
        return 2
    if args.warn_threshold < 0 or args.fail_threshold < 0:
        logger.error("Thresholds must be >= 0")
        return 2
    if args.fail_threshold < args.warn_threshold:
        logger.warning(
            "--fail-threshold (%d) < --warn-threshold (%d) — FAIL will dominate",
            args.fail_threshold, args.warn_threshold,
        )

    checkpoint: dict | None = None
    if args.checkpoint_json:
        try:
            checkpoint = load_checkpoint(args.checkpoint_json)
        except ValueError as exc:
            logger.error("Invalid checkpoint: %s", exc)
            return 2
        logger.info(
            "Loaded %d checkpoint offsets for topic '%s'",
            sum(1 for k in checkpoint if k.startswith(f"{args.topic}-")),
            args.topic,
        )

    opts = kafka_client_options()
    try:
        head, partitions = collect_head_offsets(
            args.brokers, args.topic, opts, args.max_attempts, args.retry_backoff
        )
    except ValueError as exc:
        logger.error("Cluster check failed: %s", exc)
        return 2
    except KafkaError as exc:
        logger.error(
            "Could not reach Kafka after %d attempts: %s", args.max_attempts, exc
        )
        return 2

    return evaluate(
        args.topic,
        partitions,
        head,
        checkpoint,
        args.warn_threshold,
        args.fail_threshold,
    )


if __name__ == "__main__":
    sys.exit(main())