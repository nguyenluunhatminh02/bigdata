"""
Generic Web Scraper — fetch a URL and extract clean article text.

Layer 1 (primary):   trafilatura (best extraction, handles most sites)
Layer 2 (fallback):  BeautifulSoup (manual extraction when trafilatura fails)
Layer 3 (last):      raw <body> text (better than nothing)

Usage:
    result = scrape_url("https://vnexpress.net/bai-viet")
    # => {"title": "...", "text": "...", "url": "...", ...}
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger("crawler")

# ── User-agent rotation to avoid blocks ─────────────────────────────────────
_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
]

_ua_index = 0


def _next_ua() -> str:
    global _ua_index
    ua = _USER_AGENTS[_ua_index % len(_USER_AGENTS)]
    _ua_index += 1
    return ua


# ── Public API ──────────────────────────────────────────────────────────────

def scrape_url(
    url: str,
    *,
    timeout: float = 15.0,
    max_length: int = 5000,
) -> dict[str, Any] | None:
    """Fetch *url* and extract clean text.

    Returns ``None`` on failure (network, parse, etc.).

    Returned dict keys:
        url, title, text, author, date, site_name, word_count, scraped_at
    """
    if not url or not url.startswith(("http://", "https://")):
        logger.warning("Invalid URL: %s", url)
        return None

    try:
        raw_html = _fetch(url, timeout=timeout)
    except Exception as exc:
        logger.warning("Fetch failed: %s — %s", url[:60], exc)
        return None

    if not raw_html:
        return None

    # Layer 1: trafilatura
    result = _extract_trafilatura(raw_html, url)
    if result and result.get("text"):
        text = result["text"][:max_length]
        return {
            "url": url,
            "title": (result.get("title") or "")[:200],
            "text": text,
            "author": (result.get("author") or "unknown")[:50],
            "date": result.get("date") or datetime.now(timezone.utc).isoformat(),
            "site_name": result.get("site_name") or _guess_site(url),
            "word_count": len(text.split()),
            "scraped_at": datetime.now(timezone.utc).isoformat(),
        }

    # Layer 2: BeautifulSoup fallback
    result = _extract_bs4(raw_html, url)
    if result and result.get("text"):
        text = result["text"][:max_length]
        return {
            "url": url,
            "title": (result.get("title") or "")[:200],
            "text": text,
            "author": "unknown",
            "date": datetime.now(timezone.utc).isoformat(),
            "site_name": _guess_site(url),
            "word_count": len(text.split()),
            "scraped_at": datetime.now(timezone.utc).isoformat(),
        }

    logger.warning("No text extracted from: %s", url[:60])
    return None


def _fetch(url: str, timeout: float) -> str | None:
    """Fetch URL with retry + timeout."""
    for attempt in range(2):
        try:
            with httpx.Client(
                follow_redirects=True,
                timeout=httpx.Timeout(timeout),
                headers={"User-Agent": _next_ua()},
            ) as client:
                resp = client.get(url)
                resp.raise_for_status()
                # Detect encoding
                if resp.encoding and resp.encoding.lower() != "utf-8":
                    resp.encoding = resp.encoding
                return resp.text
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                time.sleep(1)
                continue
            raise
        except Exception:
            if attempt > 0:
                raise
            time.sleep(0.5)
    return None


def _extract_trafilatura(html: str, url: str) -> dict | None:
    """Extract via trafilatura (the primary extractor)."""
    try:
        import trafilatura
        from trafilatura.settings import use_config

        config = use_config()
        config.set("DEFAULT", "EXTRACTION_TIMEOUT", "10")

        result = trafilatura.extract(
            html,
            url=url,
            output_format="dict",
            include_comments=False,
            include_tables=False,
            favor_precision=True,
            config=config,
        )
        return result  # type: ignore[return-value]
    except Exception as exc:
        logger.debug("trafilatura failed: %s", exc)
        return None


def _extract_bs4(html: str, url: str) -> dict[str, str] | None:
    """Fallback extractor using BeautifulSoup."""
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")

        # Title
        title = ""
        if soup.title:
            title = soup.title.get_text(strip=True)
        if not title:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)

        # Remove noise
        for tag in soup.find_all(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        # Article / main content
        article = soup.find("article") or soup.find("main") or soup.find("body")
        if article:
            text = article.get_text(separator="\n", strip=True)
        else:
            text = soup.get_text(separator="\n", strip=True)

        # Clean
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = text.strip()

        if len(text) < 50:
            return None

        return {"title": title, "text": text}
    except Exception as exc:
        logger.debug("BeautifulSoup fallback failed: %s", exc)
        return None


def _guess_site(url: str) -> str:
    """Extract site name from URL."""
    m = re.search(r"https?://(?:www\.)?([^/]+)", url)
    if m:
        return m.group(1)
    return "unknown"
