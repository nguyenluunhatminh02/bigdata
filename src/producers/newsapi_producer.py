"""
NewsAPI Producer — fetches news articles matching a keyword and sends to Kafka.

Environment:
  NEWSAPI_KEY        — NewsAPI.org API key
  SEARCH_KEYWORD     — keyword to search for (default: "technology")
  KAFKA_SERVERS      — default: localhost:9092
  KAFKA_TOPIC        — default: social-media-topic
  POLL_INTERVAL      — seconds between polls (default: 60)
  PAGE_SIZE          — articles per page (default: 20)
"""

import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import quote

# Ensure project root on sys.path so `src.*` imports work from any CWD
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from src.producers.base_producer import (
    StatsTracker,
    get_logger,
    install_shutdown_hook,
    make_producer,
    require_env,
    send_to_kafka,
    shutdown_requested,
    flush_all,
)

logger = get_logger("newsapi_producer")

creds = require_env("NEWSAPI_KEY")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")
SEARCH_KEYWORD = os.getenv("SEARCH_KEYWORD", "technology")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "60"))
PAGE_SIZE = int(os.getenv("PAGE_SIZE", "20"))


def _json_get(url: str) -> dict:
    req = Request(url, headers={"User-Agent": "BigDataSentiment/1.0"})
    with urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def _article_id(url: str) -> str:
    return "news_" + hashlib.md5(url.encode()).hexdigest()[:16]


def run():
    install_shutdown_hook()
    logger.info("NewsAPI Producer starting (keyword=%s, interval=%ds)", SEARCH_KEYWORD, POLL_INTERVAL)

    producer = make_producer(KAFKA_BOOTSTRAP)
    seen: set[str] = set()
    stats = StatsTracker()

    try:
        while not shutdown_requested():
            url = (
                f"https://newsapi.org/v2/everything?"
                f"q={quote(SEARCH_KEYWORD)}&pageSize={PAGE_SIZE}"
                f"&sortBy=publishedAt&apiKey={creds['NEWSAPI_KEY']}"
            )
            data = _json_get(url)

            if data.get("status") != "ok":
                logger.warning("NewsAPI error: %s", data.get("message", "unknown"))
                time.sleep(POLL_INTERVAL)
                continue

            for art in data.get("articles", []):
                source = art.get("source", {}).get("name", "unknown")
                title = art.get("title", "") or ""
                desc = art.get("description", "") or ""
                art_url = art.get("url", "")
                published = art.get("publishedAt", "")

                aid = _article_id(art_url)
                if aid in seen:
                    continue
                seen.add(aid)

                try:
                    ts = datetime.fromisoformat(published.replace("Z", "+00:00")).timestamp()
                except Exception:
                    ts = time.time()

                body = f"{title}. {desc}" if desc else title
                if len(body) < 10:
                    continue

                record = {
                    "comment_id": aid,
                    "author": source,
                    "body": body,
                    "created_utc": ts,
                    "subreddit": f"news_{SEARCH_KEYWORD}",
                }

                if send_to_kafka(producer, KAFKA_TOPIC, record, logger):
                    stats.ok()
                    logger.info("[%d] %s: %s", stats.sent, source, title[:60])
                else:
                    stats.fail()

            stats.log_summary(logger)
            time.sleep(POLL_INTERVAL)

    except Exception as exc:
        logger.error("Poll error: %s", exc)
    finally:
        flush_all()
        stats.log_summary(logger)


if __name__ == "__main__":
    run()
