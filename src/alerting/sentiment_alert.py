"""
Sentiment Alerting Script

Monitors Elasticsearch for negative sentiment spikes and prints alerts.
Designed to be run as a sidecar alongside the main pipeline.

Usage:
    python src/alerting/sentiment_alert.py
    NEG_THRESHOLD_PCT=30 python src/alerting/sentiment_alert.py   # alert if >30% negative
"""

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import URLError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("sentiment_alert")

ES_URL = os.getenv("ES_URL", "http://localhost:9200")
INDEX  = os.getenv("ES_INDEX", "reddit_sentiment_index")
WINDOW_SECONDS = int(os.getenv("ALERT_WINDOW", "120"))       # look-back window
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "30"))       # poll interval
NEG_THRESHOLD  = float(os.getenv("NEG_THRESHOLD_PCT", "25")) / 100.0  # alert threshold

def es_query(window: int) -> dict:
    """Return negative-ratio in the last `window` seconds."""
    body = {
        "size": 0,
        "query": {
            "range": {
                "timestamp": {
                    "gte": f"now-{window}s",
                    "lte": "now",
                    "format": "yyyy-MM-dd HH:mm:ss||epoch_millis"
                }
            }
        },
        "aggs": {
            "total": {"value_count": {"field": "sentiment_label.keyword"}},
            "labels": {"terms": {"field": "sentiment_label.keyword", "size": 10}},
        },
    }
    req = Request(
        f"{ES_URL}/{INDEX}/_search",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())

def format_timestamp(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

def main():
    logger.info(
        "Sentiment Alert started – window=%ds neg_threshold=%.0f%% check_interval=%ds",
        WINDOW_SECONDS, NEG_THRESHOLD * 100, CHECK_INTERVAL,
    )

    while True:
        try:
            result = es_query(WINDOW_SECONDS)
            aggs = result.get("aggregations", {})
            total = aggs.get("total", {}).get("value", 0)

            neg_count = 0
            for bucket in aggs.get("labels", {}).get("buckets", []):
                if bucket["key"] == "NEGATIVE":
                    neg_count = bucket["doc_count"]

            if total > 0:
                neg_ratio = neg_count / total
                now_str = format_timestamp(time.time())

                if neg_ratio >= NEG_THRESHOLD:
                    logger.warning(
                        "⚠ ALERT  [%s] Negative=%.1f%% (%d/%d) – exceeds threshold %.0f%%",
                        now_str, neg_ratio * 100, neg_count, total,
                        NEG_THRESHOLD * 100,
                    )
                else:
                    logger.info(
                        "OK [%s] Negative=%.1f%% (%d/%d)",
                        now_str, neg_ratio * 100, neg_count, total,
                    )
            else:
                logger.debug("No documents in window")

        except URLError as exc:
            logger.error("ES unreachable: %s", exc)
        except json.JSONDecodeError as exc:
            logger.error("JSON decode error: %s", exc)
        except Exception as exc:
            logger.error("Unexpected error: %s", exc)

        time.sleep(CHECK_INTERVAL)

if __name__ == "__main__":
    main()
