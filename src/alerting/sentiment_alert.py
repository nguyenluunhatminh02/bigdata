"""
Sentiment Alerting Daemon — consolidated (was: alert_service.py +
sentiment_alert.py). Monitors Elasticsearch for negative-sentiment spikes,
fires webhooks, and exposes Prometheus metrics.

Features (merged from the old duplicated modules):
  - env-config (ES_URL, ES_INDEX, ALERT_WINDOW, CHECK_INTERVAL, NEG_THRESHOLD_PCT,
    WEBHOOK_URL) — matches dashboard config style
  - optional ``--once`` mode (single pass, used by demo_master / tests)
  - webhook dispatch (Slack/Discord/custom) via WEBHOOK_URL
  - Prometheus ``/metrics`` on port 9101 (``ALERT_METRICS_PORT``)
  - language-aware negative aggregation (VN vs EN breakdown)

Usage:
    python src/alerting/sentiment_alert.py
    NEG_THRESHOLD_PCT=30 python src/alerting/sentiment_alert.py
    python src/alerting/sentiment_alert.py --once
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from urllib.error import URLError
from urllib.request import Request, urlopen

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("sentiment_alert")

ES_URL          = os.getenv("ES_URL", "http://localhost:9200").rstrip("/")
INDEX           = os.getenv("ES_INDEX", "reddit_sentiment_index")
WINDOW_SECONDS  = int(os.getenv("ALERT_WINDOW", "120"))        # look-back window
CHECK_INTERVAL  = int(os.getenv("CHECK_INTERVAL", "30"))        # poll interval
NEG_THRESHOLD   = float(os.getenv("NEG_THRESHOLD_PCT", "25")) / 100.0  # alert threshold
WEBHOOK_URL     = os.getenv("WEBHOOK_URL", "")
METRICS_PORT    = int(os.getenv("ALERT_METRICS_PORT", "9101"))
ES_USERNAME     = os.getenv("ES_USERNAME", "")
ES_PASSWORD     = os.getenv("ES_PASSWORD", "")

# Prometheus metrics (best-effort — prometheus_client is optional on dev)
try:
    from prometheus_client import Counter, Gauge, start_http_server

    ALERTS_FIRED = Counter("sentiment_alerts_fired_total", "Sentiment alerts fired", ["type"])
    NEG_RATIO = Gauge("sentiment_neg_ratio", "Negative ratio in window", ["language"])
    CHECK_TOTAL = Counter("sentiment_alert_checks_total", "Alert checks performed")
    _HAS_METRICS = True
except ImportError:
    _HAS_METRICS = False


def es_query(window: int) -> dict:
    """Return negative-ratio aggregations in the last `window` seconds.

    Includes a ``by_language`` breakdown using the ``language`` keyword field
    (added in Phase 3). Uses .keyword subfield when the field is text-mapped.

    NOTE (2026-09-22): the range filter uses NUMERIC epoch-millis bounds, not
    ES date-math ("now-{window}s"). elasticsearch-spark writes ``created_utc``
    (cast via ``TimestampType``) into ES as a **long epoch-millis** field, so
    date-math — which only resolves against date-mapped fields — returns a 400
    Bad Request; ``sentiment_alert.py`` then sees ``aggregations`` absent and
    silently treats the window as EMPTY. That exact bug previously zeroed the
    dashboard KPI/trend windows (fixed there too). Numeric bounds keep the
    range query type-agnostic and the alerting daemon live.
    """
    import time as _time
    now_ms = int(_time.time() * 1000)
    body = {
        "size": 0,
        "query": {
            "range": {
                "timestamp": {
                    "gte": now_ms - window * 1000,
                    "lte": now_ms,
                }
            }
        },
        "aggs": {
            "total": {"value_count": {"field": "sentiment_label.keyword"}},
            "labels": {"terms": {"field": "sentiment_label.keyword", "size": 10}},
            "by_language": {
                "terms": {"field": "language.keyword", "size": 5},
                "aggs": {
                    "labels": {"terms": {"field": "sentiment_label.keyword", "size": 10}},
                },
            },
        },
    }
    import base64 as _b64
    headers = {"Content-Type": "application/json"}
    if ES_USERNAME:
        token = _b64.b64encode(f"{ES_USERNAME}:{ES_PASSWORD}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    req = Request(
        f"{ES_URL}/{INDEX}/_search",
        data=json.dumps(body).encode(),
        headers=headers,
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def format_timestamp(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def send_webhook_alert(header: str, status_msg: str, neg_ratio: float, total_count: int) -> bool:
    """Send a Slack/Discord-compatible webhook alert. Returns True on success."""
    if not WEBHOOK_URL:
        return False
    payload = {
        "content": f"{header}\n```{status_msg}```",
        "username": "Sentiment Alert Bot",
        "embeds": [
            {
                "title": "Crisis Prevention Alert",
                "color": 15158332,  # red
                "fields": [
                    {"name": "Negative Ratio", "value": f"{neg_ratio:.2f}%", "inline": True},
                    {"name": "Window Volume", "value": str(total_count), "inline": True},
                    {"name": "Timestamp", "value": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "inline": False},
                ],
            }
        ],
    }
    try:
        req = Request(
            WEBHOOK_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=10) as resp:
            logger.info("Webhook alert sent (HTTP %d)", resp.status)
            return True
    except Exception as exc:
        logger.error("Webhook send failed: %s", exc)
        return False


def process_alert_check(es_url: str, index_name: str, threshold: float,
                        window_minutes: int, webhook_url: str = "") -> dict | None:
    """Perform one alert evaluation pass (compat with old demo_master/test API).

    Returns the alert dict if a spike fired, else None.
    """
    global ES_URL, INDEX, NEG_THRESHOLD, WEBHOOK_URL
    # Temporarily honor explicit args
    _old = (ES_URL, INDEX, NEG_THRESHOLD, WEBHOOK_URL)
    ES_URL = es_url.rstrip("/")
    INDEX = index_name
    NEG_THRESHOLD = threshold
    WEBHOOK_URL = webhook_url or WEBHOOK_URL
    try:
        result = es_query(int(window_minutes * 60))
        aggs = result.get("aggregations", {})
        total = aggs.get("total", {}).get("value", 0)
        labels = {b["key"]: b["doc_count"] for b in aggs.get("labels", {}).get("buckets", [])}
        neg_count = labels.get("NEGATIVE", 0)
        if total > 0:
            neg_ratio = neg_count / total * 100.0
            status_msg = (f"Total: {total} | NEGATIVE: {neg_count} "
                          f"({neg_ratio:.1f}%) | POSITIVE: {labels.get('POSITIVE', 0)}")
            if neg_ratio >= threshold:
                header = (f"[ALERT CRITICAL] Negative Sentiment Spike! "
                          f"({neg_ratio:.2f}% >= {threshold}%)")
                logger.warning("%s | %s", header, status_msg)
                if WEBHOOK_URL:
                    send_webhook_alert(header, status_msg, neg_ratio, total)
                return {"type": "negative_spike", "neg_ratio": neg_ratio, "total": total}
            logger.info("OK Negative=%.1f%% (threshold %.0f%%) | %s", neg_ratio, threshold, status_msg)
        return None
    finally:
        ES_URL, INDEX, NEG_THRESHOLD, WEBHOOK_URL = _old


def _main_once() -> int:
    try:
        result = es_query(WINDOW_SECONDS)
        aggs = result.get("aggregations", {})
        total = aggs.get("total", {}).get("value", 0)
        labels = {b["key"]: b["doc_count"] for b in aggs.get("labels", {}).get("buckets", [])}
        neg_count = labels.get("NEGATIVE", 0)
        by_lang = aggs.get("by_language", {}).get("buckets", [])

        now_str = format_timestamp(time.time())
        if total > 0:
            neg_ratio = neg_count / total
            status = (f"[{now_str}] Negative=%.1f%% (%d/%d)  "
                      f"VN=%d EN=%d" % (
                          neg_ratio * 100, neg_count, total,
                          _lang_count(by_lang, "vn"), _lang_count(by_lang, "en"),
                      ))
            if neg_ratio >= NEG_THRESHOLD:
                logger.warning("ALERT %s exceeds threshold %.0f%%", status, NEG_THRESHOLD * 100)
                if WEBHOOK_URL:
                    send_webhook_alert(
                        f"[ALERT] Negative spike {neg_ratio*100:.1f}%",
                        status, neg_ratio * 100, total,
                    )
                if _HAS_METRICS:
                    ALERTS_FIRED.labels(type="negative_spike").inc()
            else:
                logger.info("OK %s", status)
            if _HAS_METRICS:
                NEG_RATIO.labels(language="all").set(neg_ratio)
                NEG_RATIO.labels(language="vn").set(_lang_ratio(by_lang, "vn"))
                NEG_RATIO.labels(language="en").set(_lang_ratio(by_lang, "en"))
        else:
            logger.debug("No documents in window")
        return 0
    except URLError as exc:
        logger.error("ES unreachable: %s", exc)
        return 1
    except json.JSONDecodeError as exc:
        logger.error("JSON decode error: %s", exc)
        return 1
    except Exception as exc:
        logger.error("Unexpected error: %s", exc)
        return 1


def _lang_count(by_lang: list, code: str) -> int:
    for b in by_lang:
        if b.get("key") == code:
            labels = {x["key"]: x["doc_count"] for x in b.get("labels", {}).get("buckets", [])}
            return sum(labels.values())
    return 0


def _lang_ratio(by_lang: list, code: str) -> float:
    for b in by_lang:
        if b.get("key") == code:
            labels = {x["key"]: x["doc_count"] for x in b.get("labels", {}).get("buckets", [])}
            total = sum(labels.values())
            return labels.get("NEGATIVE", 0) / total if total else 0.0
    return 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description="Consolidated Sentiment Alerting Daemon")
    parser.add_argument("--once", action="store_true", help="Run a single pass and exit")
    args = parser.parse_args()

    if _HAS_METRICS and not args.once:
        start_http_server(METRICS_PORT)
        logger.info("Prometheus metrics on :%d", METRICS_PORT)

    logger.info(
        "Sentiment Alert started – window=%ds neg_threshold=%.0f%% check_interval=%ds",
        WINDOW_SECONDS, NEG_THRESHOLD * 100, CHECK_INTERVAL,
    )

    if args.once:
        return _main_once()

    while True:
        try:
            _main_once()
        except Exception as exc:
            logger.error("Alert loop error: %s", exc)
        if _HAS_METRICS:
            CHECK_TOTAL.inc()
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    sys.exit(main())
