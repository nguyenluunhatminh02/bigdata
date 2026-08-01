"""
RSS Feed Data Collector — fetches articles from multiple news RSS feeds.
No API keys required. Unlimited requests. High volume.

Environment:
  KAFKA_SERVERS      — default: localhost:9092
  KAFKA_TOPIC        — default: social-media-topic
  POLL_INTERVAL      — seconds between polls (default: 180)
  MAX_PER_FEED       — max articles per feed per poll (default: 10)
  FEED_URLS          — comma-separated RSS feed URLs (optional)
"""

import hashlib
import json
import os
import sys
import time
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen
from xml.etree import ElementTree

# Ensure project root on sys.path so `src.*` imports work from any CWD
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from src.producers.base_producer import (
    StatsTracker,
    get_logger,
    install_shutdown_hook,
    make_producer,
    send_to_kafka,
    shutdown_requested,
    flush_all,
)

logger = get_logger("rss_producer")

KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "180"))
MAX_PER_FEED = int(os.getenv("MAX_PER_FEED", "10"))

DEFAULT_FEEDS = [
    ("BBC News",        "https://feeds.bbci.co.uk/news/rss.xml"),
    ("CNN",             "https://rss.cnn.com/rss/edition.rss"),
    ("TechCrunch",      "https://techcrunch.com/feed/"),
    ("The Verge",       "https://www.theverge.com/rss/index.xml"),
    ("Reuters",         "https://www.reutersagency.com/feed/"),
    ("NPR",             "https://feeds.npr.org/1001/rss.xml"),
    ("ABC News",        "https://abcnews.go.com/abcnews/topstories"),
    ("Washington Post", "https://feeds.washingtonpost.com/rss/world"),
    ("Economist",       "https://www.economist.com/feeds/print-sections/77/business.xml"),
    ("Wired",           "https://www.wired.com/feed/rss"),
    ("VNExpress",       "https://vnexpress.net/rss/tin-moi-nhat.rss"),
    ("Tuoi Tre",        "https://tuoitre.vn/rss/tin-moi-nhat.rss"),
    ("Thanh Nien",      "https://thanhnien.vn/rss/home.rss"),
    ("Dan Tri",         "https://dantri.com.vn/rss/trangchu.rss"),
    ("VietnamNet",      "https://vietnamnet.vn/rss/home.rss"),
    ("Nguoi Lao Dong",  "https://www.nguoiduatin.vn/rss/trang-chu.rss"),
    ("Tien Phong",      "https://tienphong.vn/rss/home.rss"),
    ("Zing News",       "https://zingnews.vn/rss/home.rss"),
    ("CafeBiz",         "https://cafebiz.vn/rss/trang-chu.rss"),
    ("CafeF",           "https://cafef.vn/rss/trang-chu.rss"),
    ("Kenh14",          "https://kenh14.vn/rss/home.rss"),
    ("NgoiSao",         "https://ngoisao.vn/rss/home.rss"),
    ("SaoStar",         "https://www.saostar.vn/rss/trang-chu.rss"),
    ("GenK",            "https://genk.vn/rss/home.rss"),
]

FEED_URLS = os.getenv("FEED_URLS", "")
FEEDS: list[tuple[str, str]] = (
    [(f"custom_{i}", url.strip()) for i, url in enumerate(FEED_URLS.split(",")) if url.strip()]
    if FEED_URLS
    else DEFAULT_FEEDS
)


def _fetch_rss(feed_name: str, url: str) -> list[dict]:
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; BigDataSentiment/1.0)"})
        with urlopen(req, timeout=15) as r:
            raw = r.read()
    except Exception as exc:
        logger.warning("Fetch failed: %s - %s", url[:60], exc)
        return []

    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        logger.warning("Parse failed: %s - %s", url[:60], exc)
        return []

    items = []
    for item in root.iter("item"):
        title = item.findtext("title", "")
        link = item.findtext("link", "")
        desc = item.findtext("description", "")
        pub = item.findtext("pubDate", "")
        creator = item.findtext("{http://purl.org/dc/elements/1.1/}creator") or "unknown"

        if not title and not desc:
            continue

        body = f"{title}. {desc}" if desc else title
        body = body.replace("<![CDATA[", "").replace("]]>", "").strip()
        if len(body) < 20:
            continue

        ts = time.time()
        if pub:
            try:
                ts = parsedate_to_datetime(pub).timestamp()
            except Exception:
                pass

        item_id = "rss_" + hashlib.md5((link or title).encode()).hexdigest()[:16]
        items.append({
            "comment_id": item_id,
            "author": creator[:50],
            "body": body[:2000],
            "created_utc": ts,
            "subreddit": f"rss_{feed_name.lower().replace(' ','_')}",
        })

    return items[:MAX_PER_FEED]


def run():
    install_shutdown_hook()
    logger.info("RSS Producer starting with %d feeds, interval=%ds", len(FEEDS), POLL_INTERVAL)
    for name, url in FEEDS:
        logger.info("  Feed: %s - %s", name, url)

    producer = make_producer(KAFKA_BOOTSTRAP)
    seen: set[str] = set()
    stats = StatsTracker()

    try:
        while not shutdown_requested():
            for feed_name, feed_url in FEEDS:
                try:
                    articles = _fetch_rss(feed_name, feed_url)
                    for art in articles:
                        if art["comment_id"] in seen:
                            continue
                        seen.add(art["comment_id"])
                        if send_to_kafka(producer, KAFKA_TOPIC, art, logger):
                            stats.ok()
                        else:
                            stats.fail()
                    logger.info("Feed %s: %d articles", feed_name, len(articles))
                except Exception as exc:
                    logger.error("Feed %s error: %s", feed_name, exc)

            stats.log_summary(logger)
            time.sleep(POLL_INTERVAL)

    except Exception as exc:
        logger.error("Poll error: %s", exc)
    finally:
        flush_all()
        stats.log_summary(logger)


if __name__ == "__main__":
    run()
