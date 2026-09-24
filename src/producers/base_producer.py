"""
Base Producer Module — shared Kafka + logging boilerplate for all producers.

Usage:
    from src.producers.base_producer import (
        StatsTracker, build_record, get_logger, install_shutdown_hook,
        make_producer, send_to_kafka, shutdown_requested, flush_all,
    )

    record = build_record(comment_id="…", body="…", subreddit="…")
    producer = make_producer("localhost:9092")
    send_to_kafka(producer, "social-media-topic", record)

Eliminates ~70 % duplicated code across simulated, reddit, youtube,
hackernews, newsapi, rss, and data_bot producers.
"""

import json
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone

from kafka import KafkaProducer
from kafka.errors import KafkaError

# =============================================================================
# Shared logging
# =============================================================================
_LOGGERS: dict[str, logging.Logger] = {}


def get_logger(name: str, log_file: str | None = None) -> logging.Logger:
    """Return a pre-configured logger (one instance per *name*)."""
    if name in _LOGGERS:
        return _LOGGERS[name]

    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    h_stdout = logging.StreamHandler(sys.stdout)
    h_stdout.setFormatter(fmt)
    logger.addHandler(h_stdout)

    if log_file:
        h_file = logging.FileHandler(log_file, encoding="utf-8")
        h_file.setFormatter(fmt)
        logger.addHandler(h_file)

    _LOGGERS[name] = logger
    return logger


# =============================================================================
# Kafka factory — single reusable config
# =============================================================================
_KAFKA_PRODUCERS: list[KafkaProducer] = []


def make_producer(
    bootstrap: str = "localhost:9092",
    *,
    use_avro: bool = False,
    schema_registry_url: str = "",
    value_schema: object = None,
    security_protocol: str | None = None,
    sasl_mechanism: str | None = None,
    sasl_username: str | None = None,
    sasl_password: str | None = None,
) -> KafkaProducer:
    """Create a KafkaProducer with sensible defaults.

    Supports optional Avro / Schema Registry (experimental) and SASL/SSL auth
    for managed Kafka (Confluent Cloud) and the SASL-protected local cluster
    (SECURITY-CONTRACT section 1). Auth settings fall back to env vars:
        KAFKA_SECURITY_PROTOCOL, KAFKA_SASL_MECHANISM,
        KAFKA_SASL_USERNAME, KAFKA_SASL_PASSWORD
    SCRAM credentials without an explicit KAFKA_SECURITY_PROTOCOL default to
    SASL_PLAINTEXT (local loopback listener) — so producers can authenticate
    via env alone, and the default local bootstrap (no env, no args) still
    connects in plaintext without auth.
    """
    # Resolve auth from env if not passed explicitly (cloud migration, Phase 5).
    security_protocol = security_protocol or os.getenv("KAFKA_SECURITY_PROTOCOL")
    sasl_mechanism = sasl_mechanism or os.getenv("KAFKA_SASL_MECHANISM")
    sasl_username = sasl_username or os.getenv("KAFKA_SASL_USERNAME")
    sasl_password = sasl_password or os.getenv("KAFKA_SASL_PASSWORD")

    # SCRAM creds without an explicit protocol must still authenticate: default
    # to SASL_PLAINTEXT (SECURITY-CONTRACT 1.1, loopback dev listener). No creds
    # -> no auth on plaintext local bootstrap; cloud explicitly sets SASL_SSL.
    if sasl_username and sasl_password and not security_protocol:
        security_protocol = os.getenv("KAFKA_SECURITY_PROTOCOL", "") or "SASL_PLAINTEXT"

    if use_avro and schema_registry_url and value_schema:
        # Avro path (currently only used by simulated_producer)
        try:
            import avro.schema  # type: ignore
            from confluent_kafka.avro import AvroProducer  # type: ignore

            parsed = value_schema if isinstance(value_schema, str) else json.dumps(value_schema)
            schema = avro.schema.Parse(parsed)
            avro_config: dict = {
                "bootstrap.servers": bootstrap,
                "schema.registry.url": schema_registry_url,
                "acks": "all",
                "retries": 3,
                "compression.type": "gzip",
            }
            if security_protocol and sasl_username and sasl_password:
                avro_config.update({
                    "security.protocol": security_protocol,
                    "sasl.mechanism": sasl_mechanism or "PLAIN",
                    "sasl.username": sasl_username,
                    "sasl.password": sasl_password,
                })
            producer: KafkaProducer = AvroProducer(  # type: ignore[no-redef]
                avro_config,
                default_value_schema=schema,
            )
        except ImportError:
            get_logger("base_producer").warning(
                "Avro libraries not available — falling back to JSON"
            )
            use_avro = False  # fall through to JSON

    if not use_avro:
        producer_config: dict = {
            "bootstrap_servers": bootstrap,
            "value_serializer": lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
            "acks": "all",
            "retries": 3,
            "retry_backoff_ms": 200,
            "max_in_flight_requests_per_connection": 1,
            "linger_ms": 10,
            "batch_size": 32768,
            "compression_type": "gzip",
            "request_timeout_ms": 30000,
        }
        if security_protocol and sasl_username and sasl_password:
            # Mechanism default SCRAM-SHA-512, not PLAIN: PLAIN is only a
            # backwards-compat alias for legacy Confluent Cloud (SECURITY-CONTRACT
            # 1.2) and kafka-python maps *all* mechanisms onto sasl_plain_*.
            producer_config.update({
                "security_protocol": security_protocol,
                "sasl_mechanism": sasl_mechanism or "SCRAM-SHA-512",
                "sasl_plain_username": sasl_username,
                "sasl_plain_password": sasl_password,
            })
        producer = KafkaProducer(**producer_config)

    _KAFKA_PRODUCERS.append(producer)
    return producer


# =============================================================================
# Send helper
# =============================================================================
def send_to_kafka(
    producer: KafkaProducer,
    topic: str,
    data: dict,
    logger: logging.Logger | None = None,
) -> bool:
    """Send *data* to *topic* and wait for ack.  Returns ``True`` on success."""
    try:
        producer.send(topic, value=data).get(timeout=10)
        return True
    except KafkaError as exc:
        (logger or get_logger("base_producer")).error("Kafka error: %s", exc)
        return False


# =============================================================================
# Graceful shutdown (SIGINT / SIGTERM)
# =============================================================================
_SHUTDOWN_REQUESTED = False


def _signal_handler(signum: int, _frame: object) -> None:
    global _SHUTDOWN_REQUESTED
    _SHUTDOWN_REQUESTED = True
    get_logger("base_producer").warning("Signal %d received — shutting down …", signum)


def install_shutdown_hook() -> None:
    """Install graceful SIGINT / SIGTERM handlers."""
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)


def shutdown_requested() -> bool:
    """Check whether a shutdown signal was received (polling loop)."""
    return _SHUTDOWN_REQUESTED


def flush_all(timeout: int = 30) -> None:
    """Flush & close every registered Kafka producer."""
    for p in _KAFKA_PRODUCERS:
        try:
            p.flush(timeout=timeout)
            p.close(timeout=timeout)
        except Exception:
            pass
    _KAFKA_PRODUCERS.clear()


# =============================================================================
# Stats tracker
# =============================================================================
class StatsTracker:
    """Thread-safe (single-thread) stats counter."""

    def __init__(self) -> None:
        self.sent = 0
        self.errors = 0
        self.t0 = time.time()

    def ok(self) -> None:
        self.sent += 1

    def fail(self) -> None:
        self.errors += 1

    @property
    def elapsed(self) -> float:
        return time.time() - self.t0

    @property
    def rate(self) -> float:
        e = self.elapsed
        return self.sent / e if e > 0 else 0.0

    def log_summary(self, logger: logging.Logger) -> None:
        logger.info(
            "Stats: sent=%d  errors=%d  elapsed=%.1fs  rate=%.1f msg/s",
            self.sent,
            self.errors,
            self.elapsed,
            self.rate,
        )

    def log_every(self, logger: logging.Logger, interval: int = 100) -> None:
        """Log a summary line every *interval* successful sends."""
        if self.sent > 0 and self.sent % interval == 0:
            self.log_summary(logger)


# =============================================================================
# Config validation helper
# =============================================================================
def require_env(*names: str) -> dict[str, str]:
    """Check that *names* exist in ``os.environ``; exit with a message on
    first missing variable.  Returns a dict of ``{name: value}``."""
    values: dict[str, str] = {}
    missing: list[str] = []
    for n in names:
        v = os.getenv(n)
        if v:
            values[n] = v
        else:
            missing.append(n)
    if missing:
        logger = get_logger("base_producer")
        logger.error(
            "Missing required environment variable(s): %s\n"
            "  See .env.example for all available settings.",
            ", ".join(missing),
        )
        sys.exit(1)
    return values


# =============================================================================
# Common record builder helpers
# =============================================================================
def build_record(
    comment_id: str,
    body: str,
    *,
    author: str = "anonymous",
    subreddit: str = "general",
    created_utc: float | None = None,
    url: str | None = None,
) -> dict:
    """Build a standard social-media message dict.

    ``url`` is the source article/thread URL when the record comes from a
    crawl (crawler passes it through so the dashboard can link back); other
    producers (HN, Reddit, simulator, ...) omit it and the key stays absent —
    the Spark schema accepts both. Deliberately NOT included when None so the
    Kafka payload stays lean for plain social posts.
    """
    record = {
        "comment_id": comment_id,
        "author": author,
        "body": body,
        "created_utc": created_utc or time.time(),
        "subreddit": subreddit,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }
    if url:
        record["url"] = url
    return record
