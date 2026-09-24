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
# XXE: RSS feeds are untrusted third-party XML. stdlib ElementTree does NOT
# expand external entities (no XXE by default) and Python bounds entity
# expansion (billion-laughs fails fast, ~1e6 limit) — accepted for the
# crawl worker. Content we log passes through logger %s-formatting.
from xml.etree import ElementTree

import httpx

# Ensure project root on sys.path so `src.*` imports work from any CWD
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from crawler.web_scraper import scrape_url

logger = logging.getLogger("crawler")

from urllib.parse import parse_qs as _parse_qs, urlparse as _urlparse


def _extract_bing_news_url(link: str) -> str | None:
    """Extract the real publisher URL from a Bing News apiclick link.

    Bing News RSS items link to ``www.bing.com/news/apiclick.aspx?...&url=<real>``
    where *url* is URL-encoded. When the param is missing the link is unusable
    (no publisher page) → return None so the caller can skip/fallback.
    """
    if not link or "apiclick" not in link:
        return link if link.startswith("http") else None
    qs = _parse_qs(_urlparse(link).query)
    real = qs.get("url", [None])[0]
    return real if real else None

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US"
BING_NEWS_RSS = "https://www.bing.com/news/search?q={query}&format=rss&setlang=en-us&cc=us"
UA = "Mozilla/5.0 (compatible; BigDataCrawler/1.0)"


# ── Search ──────────────────────────────────────────────────────────────────


def search_news(
    keyword: str,
    max_results: int = 5,
    *,
    language: str = "en",
) -> list[dict[str, Any]]:
    """Search news for *keyword* via Bing News RSS, falling back to Google News RSS.

    Bing is tried first because its items carry the real publisher URL
    (→ scrape_url can fetch the full article body). Google News items link to
    ``news.google.com/rss/articles/CBMi...`` redirect URLs which the SSRF policy
    refuses, so however many items it returns, article bodies cannot be scraped
    from them — they are only used as a title+snippet fallback.

    Bing is not 100% reliable (rate-limited / anti-bot returns junk XML), so any
    failure or empty result falls through to Google News RSS, which is stable.

    Returns a list of dicts with keys: url, title, source, published, snippet.
    """
    if not keyword or not keyword.strip():
        logger.warning("Empty search keyword")
        return []

    items = search_bing_news(keyword, max_results, language=language)
    if items:
        return items
    logger.info("Bing returned no results for '%s' → Google News fallback", keyword)
    return search_google_news(keyword, max_results, language=language)


def search_bing_news(
    keyword: str,
    max_results: int = 5,
    *,
    language: str = "en",
) -> list[dict[str, Any]]:
    """Search Bing News RSS (direct publisher URLs). Empty list on failure."""
    # Note: Bing does not honour `language:` (it is a literal keyword there);
    # setlang/cc already scope the market. language is accepted for parity but
    # intentionally NOT appended to the query.
    query = quote(keyword)
    url = BING_NEWS_RSS.format(query=query)
    try:
        with httpx.Client(follow_redirects=True, timeout=15) as client:
            resp = client.get(url, headers={"User-Agent": UA})
            resp.raise_for_status()
    except Exception as exc:
        logger.warning("Bing News RSS fetch failed: %s", exc)
        return []
    return _parse_bing_rss(resp.text)[:max_results]


def search_google_news(
    keyword: str,
    max_results: int = 5,
    *,
    language: str = "en",
) -> list[dict[str, Any]]:
    """Search Google News RSS (link is a redirect URL; title+snippet only)."""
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


def _parse_bing_rss(xml: str) -> list[dict[str, Any]]:
    """Parse Bing News RSS XML into structured items (direct publisher URLs).

    Bing items differ from Google News:
      - ``<title>`` is clean (no source prefix, no leading dash)
      - ``<description>`` is plain text (no HTML)
      - ``<link>`` is an apiclick redirect → real URL via ``url=`` param
      - source comes from ``<Source>`` (namespaced) or falls back to the host
    """
    results = []
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        # Bing anti-bot can return junk that is not XML — treat as no results
        # so the caller falls back to Google News.
        logger.warning("Bing RSS parse error (likely rate-limited): %s", exc)
        return []

    ns = ""
    # Find the namespaced Source tag (Bing puts everything in a default ns)
    for item in root.iter("item"):
        title = item.findtext("title", "")
        link = item.findtext("link", "")
        pub_date = item.findtext("pubDate", "")
        source_el = item.find("Source")
        if source_el is None:
            source_el = _find_namespaced(item, "Source")
        source = (source_el.text or "").strip() if source_el is not None and source_el.text else ""
        description = item.findtext("description", "")

        if not title or not link:
            continue

        real_url = _extract_bing_news_url(link)
        if not real_url:
            continue  # apiclick without url= → useless, skip

        ts = time.time()
        if pub_date:
            try:
                from email.utils import parsedate_to_datetime
                ts = parsedate_to_datetime(pub_date).timestamp()
            except Exception:
                pass

        results.append({
            "url": real_url,
            "title": title.strip()[:300],
            "source": source or _guess_source(real_url),
            "published": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
            "published_ts": ts,
            "snippet": description.strip()[:300],
        })

    logger.info("Bing parse: %d items", len(results))
    return results


def _find_namespaced(item, tag: str):
    """Find a child tag regardless of XML namespace (Bing namespaces all)."""
    for child in item:
        if child.tag.split("}")[-1] == tag or child.tag == tag:
            return child
    return None


def _parse_rss(xml: str) -> list[dict[str, Any]]:
    """Parse Google News RSS XML into structured items."""
    results = []
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        logger.warning("RSS parse error: %s", exc)
        return []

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
    """Extract the real article URL from a Google News redirect link.

    Two flavours:
      - old ``?url=<real>`` links: unwrap the param directly (no network).
      - modern ``/rss/articles/GW…`` links: NOT resolvable server-side —
        Google's interstitial bundle keeps the real URL client-side only
        (a GET of the GW link 302s to the same host with a ``hl/gl/ceid``
        query, never to the publisher). Resolving would require executing
        Google's JS, which the SSRF-guarded crawler must not do; the GW
        link is returned as-is and the SSRF policy decides whether the
        host may be fetched at all (else None → caller keeps title+snippet).
    """
    from urllib.parse import parse_qs

    if "news.google.com" in link and "url=" in link:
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
    from src.producers.base_producer import (
        build_record,
        get_logger,
        make_producer,
        send_to_kafka,
    )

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
            "published_ts": item.get("published_ts", time.time()),
            "snippet": item.get("snippet", "")[:300],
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
                # Google snippets carry raw <a href=...> HTML — strip before use
                snippet = re.sub(r"<[^>]+>", "", item.get("snippet", "")).strip()
                article["text"] = f"{item['title']}. {snippet}"

        articles.append(article)

    # Push to Kafka
    pushed = 0
    try:
        kafka_bootstrap = __import__("os").getenv("KAFKA_SERVERS", "localhost:9092")
        topic = __import__("os").getenv("KAFKA_TOPIC", "social-media-topic")

        producer = make_producer(kafka_bootstrap)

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
                url=art.get("url") or None,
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
        "scraped": sum(1 for a in articles if a["text"] and not a["scrape_error"]),
        "pushed": pushed,
        "articles": articles[:max_results],
        "duration": duration,
        "message": (
            f"✅ Đã crawl **{len(articles)} bài** về _{keyword}_ "
            f"trong {duration:.1f}s. "
            f"Đã push **{len(articles)}** bài vào pipeline."
        ),
    }
