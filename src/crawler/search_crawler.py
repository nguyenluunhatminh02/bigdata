"""
Search Crawler — find articles via Google News RSS, return URLs for scraping.

No API key needed. Google News RSS is free and unlimited.

Usage:
    urls = search_news("AI", max_results=5)
    # => ["https://...", "https://..."]
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlparse
from xml.etree import ElementTree

import httpx

# Ensure project root on sys.path so `src.*` imports work from any CWD
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from crawler.web_scraper import scrape_url

logger = logging.getLogger("crawler")

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US"
UA = "Mozilla/5.0 (compatible; BigDataCrawler/1.0)"


# ── Search ──────────────────────────────────────────────────────────────────


def search_news(
    keyword: str,
    max_results: int = 5,
    *,
    language: str = "en",
) -> list[dict[str, Any]]:
    """Search Google News RSS for *keyword*.

    Returns a list of dicts with keys: url, title, source, published, snippet.
    """
    if not keyword or not keyword.strip():
        logger.warning("Empty search keyword")
        return []

    query = quote(f"{keyword} language:{language}")
    url = GOOGLE_NEWS_RSS.format(query=query)

    try:
        with httpx.Client(follow_redirects=True, timeout=15) as client:
            resp = client.get(url, headers={"User-Agent": UA})
            resp.raise_for_status()
    except Exception as exc:
        logger.warning("Google News RSS fetch failed: %s", exc)
        return []

    items = _parse_rss(resp.text)
    logger.info("Search '%s': found %d items", keyword, len(items))
    return items[:max_results]


def _parse_rss(xml: str) -> list[dict[str, Any]]:
    """Parse Google News RSS XML into structured items."""
    results = []
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        logger.warning("RSS parse error: %s", exc)
        return []

    # Namespace: RSS 2.0 with Atom namespace for Google News
    ns = {"atom": "http://www.w3.org/2005/Atom"}

    for item in root.iter("item"):
        title = item.findtext("title", "")
        link = item.findtext("link", "")
        pub_date = item.findtext("pubDate", "")
        source = item.findtext("source", "")
        description = item.findtext("description", "")

        if not title or not link:
            continue

        # Google News wraps URLs; extract the real one
        real_url = _extract_google_news_url(link)

        # Clean title (Google News prefixes source)
        clean_title = re.sub(r"^\s*-\s*", "", title).strip()

        # Parse date
        ts = time.time()
        if pub_date:
            try:
                from email.utils import parsedate_to_datetime
                ts = parsedate_to_datetime(pub_date).timestamp()
            except Exception:
                pass

        results.append({
            "url": real_url or link,
            "title": clean_title[:300],
            "source": source or _guess_source(real_url or link),
            "published": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
            "published_ts": ts,
            "snippet": (description or "")[:300],
        })

    return results


def _extract_google_news_url(link: str) -> str | None:
    """Extract the real article URL from a Google News redirect link."""
    if "news.google.com" in link and "url=" in link:
        from urllib.parse import parse_qs

        parsed = urlparse(link)
        qs = parse_qs(parsed.query)
        return qs.get("url", [None])[0]
    return link if link.startswith("http") else None


def _guess_source(url: str) -> str:
    if not url:
        return "unknown"
    m = re.search(r"https?://(?:www\.)?([^/]+)", url)
    if m:
        return m.group(1).split(".")[-2].title() if m.group(1) else "unknown"
    return "unknown"


# ── Crawl & Push (search + scrape + push to Kafka) ──────────────────────────


def crawl_and_push_keyword(
    keyword: str,
    max_results: int = 5,
    *,
    skip_scrape: bool = False,
) -> dict[str, Any]:
    """Search *keyword*, scrape each result, push into Kafka.

    Returns a summary dict:
        {"keyword": str, "found": int, "scraped": int, "pushed": int,
         "articles": [...], "duration": float}
    """
    from src.producers.base_producer import build_record, get_logger, make_producer, send_to_kafka

    t0 = time.time()
    logger.info("Crawl started: keyword='%s' max=%d", keyword, max_results)

    items = search_news(keyword, max_results)
    if not items:
        return {
            "keyword": keyword,
            "found": 0,
            "scraped": 0,
            "pushed": 0,
            "articles": [],
            "duration": time.time() - t0,
            "message": f"Không tìm thấy kết quả cho '{keyword}'",
        }

    articles = []
    for item in items:
        article = {
            "url": item["url"],
            "title": item["title"],
            "source": item["source"],
            "published": item["published"],
            "text": "",
            "scrape_error": None,
        }

        if not skip_scrape and item["url"]:
            scraped = scrape_url(item["url"], timeout=12)
            if scraped:
                article["text"] = scraped.get("text", "")[:2000]
                article["title"] = scraped.get("title", "") or article["title"]
            else:
                article["scrape_error"] = "Could not extract text"
                article["text"] = f"{item['title']}. {item['snippet']}"

        articles.append(article)

    # Push to Kafka
    try:
        kafka_bootstrap = __import__("os").getenv("KAFKA_SERVERS", "localhost:9092")
        topic = __import__("os").getenv("KAFKA_TOPIC", "social-media-topic")

        producer = make_producer(kafka_bootstrap)
        pushed = 0

        for art in articles:
            body = art["text"] or f"{art['title']}. {art.get('snippet', '')}"
            if len(body) < 20:
                continue  # skip empty

            # Build a stable ID from URL
            url_hash = hashlib.md5((art["url"] or art["title"]).encode()).hexdigest()[:16]
            record = build_record(
                comment_id=f"crawl_{url_hash}",
                author=art.get("source", "crawler"),
                body=body[:2000],
                subreddit=f"crawl_{keyword.lower().replace(' ', '_')}",
                created_utc=art.get("published_ts", time.time()),
            )

            if send_to_kafka(producer, topic, record):
                pushed += 1

        producer.flush()
        logger.info("Pushed %d/%d articles to Kafka", pushed, len(articles))
    except Exception as exc:
        logger.error("Kafka push failed: %s", exc)
        from src.producers.base_producer import get_logger
        get_logger("crawler").error("Kafka push failed: %s", exc)

    duration = time.time() - t0
    return {
        "keyword": keyword,
        "found": len(items),
        "scraped": sum(1 for a in articles if a["text"]),
        "pushed": pushed,
        "articles": articles[:max_results],
        "duration": duration,
        "message": (
            f"✅ Đã crawl **{len(articles)} bài** về _{keyword}_ "
            f"trong {duration:.1f}s. "
            f"Đã push **{len(articles)}** bài vào pipeline."
        ),
    }
