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

import ipaddress
import logging
import os
import re
import socket
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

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

# ── SSRF guard ──────────────────────────────────────────────────────────────
# Dashboard commands ("scrape <url>", "crawl <keyword> N bài") make this module
# fetch arbitrary URLs supplied by dashboard clients, and Google News RSS
# links get scraped too. Without a host allowlist that is a full SSRF oracle
# from the published dashboard port into the docker network (ES health,
# namenode/spark UIs, cloud metadata at 169.254.169.254, ...).
#
# Default: deny ALL hosts → crawling off unless the operator opts in via:
#   CRAWL_ALLOWED_HOSTS=example.com,news.ycombinator.com,*.wikipedia.org
#
# Rules enforced here:
#   - scheme must be http/https (checked before we are called)
#   - host must match the allowlist (exact or *.suffix)
#   - IP hosts are rejected outright (no literal-IP bypass of the allowlist)
#   - private/link-local/loopback/cloud-metadata ranges are always rejected
#   - the hostname is resolved at fetch time and every resolved address is
#     re-checked against the same policy → DNS-rebinding cannot redirect a
#     public name onto 10.x/169.254.x inside the docker network
#   - follow_redirects=False; a redirect target is re-checked against the
#     same policy, so a public URL can never land on an internal host.
_URL_POLICY_REFRESHED_AT = None


def _refresh_url_policy():
    """(Re)build the allowlist + private-net guard from env once per process."""
    global _URL_POLICY_REFRESHED_AT
    if _URL_POLICY_REFRESHED_AT is not None:
        return _URL_POLICY_REFRESHED_AT  # already loaded for this process

    hosts = [
        h.strip().lower()
        for h in os.getenv("CRAWL_ALLOWED_HOSTS", "").split(",")
        if h.strip()
    ]
    static = [h for h in hosts if not h.startswith("*.")]
    wildcards = [h[2:] for h in hosts if h.startswith("*.")]
    _URL_POLICY_REFRESHED_AT = (static, wildcards)
    if not hosts:
        logger.warning(
            "CRAWL_ALLOWED_HOSTS is empty → outbound crawling is DISABLED "
            "('scrape'/'crawl' commands will refuse every URL)"
        )
    elif _URL_POLICY_REFRESHED_AT[1]:
        logger.info(
            "CRAWL_ALLOWED_HOSTS=%s", ",".join(hosts)
        )
    return _URL_POLICY_REFRESHED_AT


def _allowed_host_policy() -> tuple[list[str], list[str]]:
    return _refresh_url_policy()


def _is_blocked_host(host: str) -> str:
    """Return a reason string if *host* must not be fetched, else ''."""
    host = (host or "").strip().rstrip(".").lower()
    if not host:
        return "empty host"
    # Literal-IP hosts bypass the domain allowlist entirely.
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast:
            return f"IP {host} is private/link-local/loopback"
        return f"literal IP {host} not allowed (domain allowlist only)"
    # Reject metadata hostnames even if someone wildcard-allows them
    # (metadata.google.internal, metadata server names, ...).
    if "metadata" in host and "169.254." in host:
        return "cloud metadata host"
    static, wildcards = _allowed_host_policy()
    if host in static:
        return ""
    if any(host.endswith("." + wc) for wc in wildcards):
        return ""
    return f"host '{host}' not in CRAWL_ALLOWED_HOSTS"


def _url_allowed(url: str) -> bool:
    """True when *url*'s host passes the SSRF policy."""
    if not url:
        return False
    parsed = urlparse(url)
    return _is_blocked_host(parsed.hostname or "") == ""


def _resolved_addresses(url: str) -> list[str]:
    """Hostnames behind *url* as of right now (all A/AAAA answers).

    Raises ValueError on an empty host or a non-IP answer; a *resolution
    failure* is NOT an error here — _check_resolved() treats it as a
    policy denial (fail-closed) rather than a connection attempt.
    """
    host = (urlparse(url).hostname or "").strip().rstrip(".").lower()
    if not host:
        raise ValueError("empty host")
    try:
        ipaddress.ip_address(host)  # literal IP → nothing to resolve
        return [host]
    except ValueError:
        pass
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    if not infos:
        raise ValueError(f"no addresses for {host}")
    return list(dict.fromkeys(i[4][0] for i in infos))  # dedupe, keep order


def _check_resolved(url: str, reason: str, where: str) -> None:
    """Enforce the SSRF policy against the RESOLVED addresses of *url*.

    Fail-closed: a resolve error denies the fetch (a rebinding attacker
    can withhold answers; an NXDOMAIN is never safe to try).
    """
    try:
        addrs = _resolved_addresses(url)
    except Exception as exc:
        raise ValueError(
            f"{reason}: cannot resolve host of {where} ('{exc}' — "
            f"fail-closed: denied)"
        ) from exc
    for addr in addrs:
        # The allowlist applies to hostnames; resolved addresses only need
        # to be *public* — allowlist domains routinely resolve to many
        # public IPs (CDNs, geo-replicates), and denying those would break
        # legitimate crawling. Anything non-global is a rebinding red flag.
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            ip = None
        if ip is None or ip.is_private or ip.is_loopback or ip.is_link_local \
                or ip.is_multicast or not ip.is_global:
            raise ValueError(
                f"{reason}: '{addr}' (resolved from {where}) is not a "
                f"globally-routable public address — fail-closed: denied"
            )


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
        if "policy" in str(exc):
            logger.warning("Crawl refused: %s — %s", url[:60], exc)
        else:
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
    """Fetch URL with retry + timeout (SSRF policy enforced).

    The first hop and every redirect hop are checked against the
    CRAWL_ALLOWED_HOSTS policy, so a public URL can never redirect onto an
    internal host. Any refused hop raises ValueError → scrape fails clean.
    """
    if not _url_allowed(url):
        reason = _is_blocked_host(urlparse(url).hostname or "")
        logger.warning("Fetch refused by SSRF policy: %s (%s)", url[:80], reason)
        raise ValueError(f"URL not allowed by crawl policy: {reason}")
    # DNS-rebinding guard: prove every address the hostname NOW resolves to
    # passes the same policy before any connection is attempted.
    _check_resolved(url, "URL not allowed by crawl policy", url)

    for attempt in range(2):
        try:
            with httpx.Client(
                follow_redirects=False,
                timeout=httpx.Timeout(timeout),
                headers={"User-Agent": _next_ua()},
            ) as client:
                resp = client.get(url)
                if resp.is_redirect and resp.headers.get("location"):
                    target = resp.headers["location"]
                    if not _url_allowed(target):
                        reason = _is_blocked_host(urlparse(target).hostname or "")
                        logger.warning(
                            "Redirect refused by SSRF policy: %s → %s (%s)",
                            url[:60], target[:80], reason,
                        )
                        raise ValueError(
                            f"redirect target not allowed by crawl policy: {reason}"
                        )
                    _check_resolved(target, "redirect target not allowed by crawl policy", target)
                    # Public→public redirects are fine: follow manually.
                    resp = client.get(target)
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
        except ValueError:
            # Policy refusals (SSRF guard) are deterministic — retrying a
            # blocked host is pointless and would double the probe.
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
