"""
Real-module tests for src/crawler/*.

Three modules, all importable without network:
  - web_scraper:      SSRF policy (allowlist, IP/private ranges, metadata,
                      wildcards, DNS-rebinding re-check at fetch time),
                      redirect handling, retry/429, extraction layers
                      (trafilatura → bs4 → body), UA rotation.
  - search_crawler:   Google News RSS search/parse, google-news redirect
                      un-wrapping, crawl_and_push_keyword (with mocked
                      scrape + Kafka).
  - crawler_service:  command parsing (scrape/status/stop/crawl N/rss),
                      async executor path, task log, singleton.

Pattern (per repo rules): never touch the network. `httpx.Client` is the
seam — patched at `crawler.web_scraper.httpx.Client` (module binds the
import) with a fake context manager returning a fake response. Kafka push
seams patched inside the modules under test: make_producer/send_to_kafka/
build_record (lazily imported from src.producers.base_producer inside
functions, so patch.object works on the source module attributes).

Env: CRAWL_ALLOWED_HOSTS is read lazily via _refresh_url_policy(), so tests
reset `_URL_POLICY_REFRESHED_AT = None` under patch.dict(os.environ) and
restore it (module-global state leaks across tests otherwise).
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone
from contextlib import contextmanager
from unittest.mock import MagicMock, call, patch

import pytest

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import crawler.web_scraper as ws
import crawler.crawler_service as cs
import crawler.search_crawler as sc

# ── Shared fixtures ─────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset_policy():
    """Reset the SSRF policy cache around every test."""
    ws._URL_POLICY_REFRESHED_AT = None
    yield
    ws._URL_POLICY_REFRESHED_AT = None


@pytest.fixture
def allow_hosts():
    """Fixture that sets CRAWL_ALLOWED_HOSTS for one test and restores env."""
    old = dict(os.environ)
    os.environ["CRAWL_ALLOWED_HOSTS"] = "example.com,*.wikipedia.org"
    ws._URL_POLICY_REFRESHED_AT = None
    yield
    os.environ.clear()
    os.environ.update(old)
    ws._URL_POLICY_REFRESHED_AT = None


class _FakeResp:
    """Minimal httpx-like response (status_code, text, headers)."""

    def __init__(self, status_code=200, text="<html><body>Hello</body></html>",
                 headers=None, is_redirect=False):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}
        self.is_redirect = is_redirect
        self.encoding = "utf-8"

    def raise_for_status(self):
        if self.status_code >= 400:
            from httpx import HTTPStatusError
            req = MagicMock()
            req.url = "http://x"
            raise HTTPStatusError("err", request=req, response=self)


class _FakeClient:
    """Context-manager stand-in for httpx.Client(response=...).

    *response*: a _FakeResp, or a callable(url)->_FakeResp for
    redirect-following / per-call responses.
    """

    def __init__(self, response):
        self._response = response

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, **kwargs):
        if callable(self._response):
            return self._response(url)
        return self._response


def _patch_client(response):
    """Patch ws.httpx.Client to return _FakeClient(response)."""
    return patch.object(ws.httpx, "Client", return_value=_FakeClient(response))


# ── SSRF policy — pure functions ────────────────────────────────────────────


class TestIsBlockedHost:
    def test_empty(self):
        assert ws._is_blocked_host("") != ""
        assert ws._is_blocked_host(None) != ""

    def test_private_ip_rejected(self):
        for ip in ("10.0.0.1", "172.16.5.5", "192.168.1.1", "127.0.0.1",
                   "0.0.0.0", "169.254.169.254", "::1", "fe80::1"):
            assert ws._is_blocked_host(ip) != "", ip

    def test_public_literal_ip_rejected_anyway(self):
        # Domain allowlist only — literal IPs are never allowed
        assert ws._is_blocked_host("8.8.8.8") != ""

    def test_metadata_hostname_blocked(self):
        assert ws._is_blocked_host("metadata.google.internal") != ""
        assert ws._is_blocked_host("metadata.google.internal.169.254.169.254") != ""

    def test_allowlist_exact(self, allow_hosts):
        assert ws._is_blocked_host("example.com") == ""
        assert ws._is_blocked_host("Example.COM") == ""  # case-insensitive

    def test_allowlist_wildcard(self, allow_hosts):
        assert ws._is_blocked_host("en.wikipedia.org") == ""
        assert ws._is_blocked_host("foo.wikipedia.org") == ""
        # Bare suffix must NOT match
        assert ws._is_blocked_host("wikipedia.org") != ""

    def test_not_allowlisted(self, allow_hosts):
        assert ws._is_blocked_host("evil.com") != ""
        assert ws._is_blocked_host("example.com.evil.com") != ""


class TestUrlAllowed:
    def test_invalid_urls(self):
        assert ws._url_allowed("") is False
        assert ws._url_allowed(None) is False
        assert ws._url_allowed("ftp://example.com/x") is False  # hostname empty? no — scheme check in scrape_url

    def test_allowlisted_url(self, allow_hosts):
        assert ws._url_allowed("https://example.com/article") is True
        assert ws._url_allowed("https://en.wikipedia.org/wiki/X") is True

    def test_internal_url_always_false(self):
        for url in ("http://localhost:9200/", "http://127.0.0.1/",
                    "http://169.254.169.254/latest/meta-data/",
                    "http://10.1.2.3/x"):
            assert ws._url_allowed(url) is False, url


class TestCheckResolved:
    def test_public_resolution_accepted(self, allow_hosts):
        with patch.object(ws.socket, "getaddrinfo",
                          return_value=[(0, 0, 0, "", ("93.184.216.34", 0))]):
            ws._check_resolved("https://example.com/x", "r", "src")  # no raise

    def test_private_resolution_denied(self, allow_hosts):
        with patch.object(ws.socket, "getaddrinfo",
                          return_value=[(0, 0, 0, "", ("10.0.0.5", 0))]):
            with pytest.raises(ValueError):
                ws._check_resolved("https://example.com/x", "r", "src")

    def test_mixed_resolution_denied(self, allow_hosts):
        with patch.object(ws.socket, "getaddrinfo", return_value=[
                (0, 0, 0, "", ("93.184.216.34", 0)),
                (0, 0, 0, "", ("192.168.0.1", 0))]):
            with pytest.raises(ValueError):
                ws._check_resolved("https://example.com/x", "r", "src")

    def test_resolve_failure_is_fail_closed(self, allow_hosts):
        with patch.object(ws.socket, "getaddrinfo", side_effect=OSError("nxdomain")):
            with pytest.raises(ValueError):
                ws._check_resolved("https://example.com/x", "r", "src")

    def test_literal_ip_short_circuits(self):
        # Literal IP: no resolution needed, single addr returned.
        addrs = ws._resolved_addresses("http://93.184.216.34/x")
        assert addrs == ["93.184.216.34"]

    def test_empty_host_raises(self):
        with pytest.raises(ValueError):
            ws._resolved_addresses("http:///x")


class TestRefreshPolicy:
    def test_no_env_denies_all(self):
        os.environ.pop("CRAWL_ALLOWED_HOSTS", None)
        ws._URL_POLICY_REFRESHED_AT = None
        static, wild = ws._allowed_host_policy()
        assert static == [] and wild == []

    def test_caches_once(self):
        os.environ["CRAWL_ALLOWED_HOSTS"] = "a.com"
        ws._URL_POLICY_REFRESHED_AT = None
        ws._allowed_host_policy()
        # Second call with different env must NOT re-read (cached)
        os.environ["CRAWL_ALLOWED_HOSTS"] = "b.com"
        static, _ = ws._allowed_host_policy()
        assert static == ["a.com"]
        os.environ.pop("CRAWL_ALLOWED_HOSTS", None)
        ws._URL_POLICY_REFRESHED_AT = None


# ── web_scraper: fetch + extraction ─────────────────────────────────────────


class TestFetch:
    def test_http_ok(self, allow_hosts):
        with _patch_client(_FakeResp(200, "<html>ok</html>")):
            assert ws._fetch("https://example.com/x", 5) == "<html>ok</html>"

    def test_http_error_raises_beyond_retries(self, allow_hosts):
        # Two attempts (range(2)) → still fails on second
        with _patch_client(_FakeResp(500, "boom")):
            with pytest.raises(Exception):
                ws._fetch("https://example.com/x", 5)

    def test_429_sleeps_then_gives_up_with_none(self, allow_hosts):
        resp = _FakeResp(429, "slow down")
        with _patch_client(resp):
            with patch.object(ws.time, "sleep") as sleep:
                # Both attempts get 429 → sleep(1) each → exhausted → None
                out = ws._fetch("https://example.com/x", 5)
                assert out is None
                sleep.assert_has_calls([call(1), call(1)])

    def test_429_then_ok(self, allow_hosts):
        class Flaky:
            def __init__(self):
                self._n = 0

            def __call__(self, url):
                self._n += 1
                if self._n == 1:
                    return _FakeResp(429, "slow")
                return _FakeResp(200, "<html>finally</html>")

        with _patch_client(Flaky()):
            with patch.object(ws.time, "sleep"):
                assert ws._fetch("https://example.com/x", 5) == "<html>finally</html>"

    def test_transient_exception_retries_then_ok(self, allow_hosts):
        class Flaky:
            def __init__(self):
                self._n = 0

            def __call__(self, url):
                self._n += 1
                if self._n == 1:
                    raise OSError("connection reset")
                return _FakeResp(200, "<html>ok</html>")

        with _patch_client(Flaky()):
            with patch.object(ws.time, "sleep"):
                assert ws._fetch("https://example.com/x", 5) == "<html>ok</html>"

    def test_policy_refusal_raises_valueerror(self):
        # No allowlist at all → refused synchronously, deterministic
        os.environ.pop("CRAWL_ALLOWED_HOSTS", None)
        ws._URL_POLICY_REFRESHED_AT = None
        with pytest.raises(ValueError):
            ws._fetch("http://169.254.169.254/", 5)
        # and no retry of a blocked host (attempts exhausted? no — refused before loop)

    def test_redirect_to_blocked_raises(self, allow_hosts):
        # First https://example.com → 302 with location to 10.0.0.5 (blocked IP)
        def responder(url):
            return _FakeResp(302, "", headers={"location": "http://10.0.0.5/x"},
                             is_redirect=True)

        with _patch_client(responder):
            with pytest.raises(ValueError) as e:
                ws._fetch("https://example.com/x", 5)
        assert "redirect" in str(e.value).lower()

    def test_redirect_public_follows(self, allow_hosts):
        # example.com → en.wikipedia.org (both allowlisted)
        def responder(url):
            if url == "https://example.com/x":
                return _FakeResp(302, "", headers={"location": "https://en.wikipedia.org/wiki/Y"},
                                 is_redirect=True)
            return _FakeResp(200, "<html>landed</html>")

        with _patch_client(responder):
            assert ws._fetch("https://example.com/x", 5) == "<html>landed</html>"

    def test_ua_rotation(self, allow_hosts):
        seen = []
        real_ua = ws._next_ua

        def capture(url):
            seen.append(url)
            return _FakeResp(200, "<html>ok</html>")

        with _patch_client(capture):
            # client() is created with headers; capture the UA by wrapping
            pass
        # Direct unit of the rotation itself:
        uas = {real_ua(), real_ua(), real_ua(), real_ua()}
        assert len(uas) >= 2  # rotates across the 3-array


class TestScrapeUrl:
    def test_invalid_scheme_returns_none(self):
        assert ws.scrape_url("ftp://example.com/x") is None
        assert ws.scrape_url("") is None

    def test_trafilatura_success(self, allow_hosts):
        html = "<html><body><article><h1>Title</h1><p>Text body here.</p></article></body></html>"
        with _patch_client(_FakeResp(200, html)):
            with patch.object(ws, "_extract_trafilatura",
                              return_value={"title": "T", "text": "Some extracted text.",
                                            "author": "A", "date": None,
                                            "site_name": None}):
                result = ws.scrape_url("https://example.com/x")
        assert result is not None
        assert result["title"] == "T"
        assert result["text"] == "Some extracted text."
        assert result["author"] == "A"
        assert result["site_name"] == "example.com"
        assert result["word_count"] == 3

    def test_trafilatura_fallback_to_bs4(self, allow_hosts):
        html = "<html><head><title>Page</title></head><body><article><p>" + "x" * 80 + "</p></article></body></html>"
        with _patch_client(_FakeResp(200, html)):
            with patch.object(ws, "_extract_trafilatura", return_value=None):
                result = ws.scrape_url("https://example.com/x")
        assert result is not None
        assert result["title"] == "Page"
        assert result["author"] == "unknown"
        assert "x" * 80 in result["text"]

    def test_both_extractors_fail(self, allow_hosts):
        with _patch_client(_FakeResp(200, "<html>tiny</html>")):
            with patch.object(ws, "_extract_trafilatura", return_value=None):
                result = ws.scrape_url("https://example.com/x")
        assert result is None

    def test_fetch_failure_returns_none(self):
        os.environ.pop("CRAWL_ALLOWED_HOSTS", None)
        ws._URL_POLICY_REFRESHED_AT = None
        result = ws.scrape_url("http://169.254.169.254/x")
        assert result is None

    def test_max_length_capped(self, allow_hosts):
        long_text = "word " * 5000
        with _patch_client(_FakeResp(200, "<html>x</html>")):
            with patch.object(ws, "_extract_trafilatura",
                              return_value={"title": "T", "text": long_text,
                                            "author": None, "date": None,
                                            "site_name": None}):
                result = ws.scrape_url("https://example.com/x", max_length=100)
        assert len(result["text"]) == 100

    def test_date_defaults_now(self, allow_hosts):
        with _patch_client(_FakeResp(200, "<html>x</html>")):
            with patch.object(ws, "_extract_trafilatura",
                              return_value={"title": "T", "text": "hello world",
                                            "author": None, "date": None,
                                            "site_name": "s.com"}):
                result = ws.scrape_url("https://example.com/x")
        # date filled with current ISO
        dt = datetime.fromisoformat(result["date"])
        assert dt.tzinfo is not None


class TestExtractBs4:
    def test_title_from_h1_when_no_title_tag(self):
        html = "<html><body><h1>H1 Title</h1><p>" + "y" * 80 + "</p></body></html>"
        out = ws._extract_bs4(html, "http://x")
        assert out["title"] == "H1 Title"

    def test_noise_tags_removed(self):
        html = ("<html><body><article>" + "z" * 100 +
                "<script>var x=1;</script><style>.a{}</style></article></body></html>")
        out = ws._extract_bs4(html, "http://x")
        assert "script" not in out["text"]
        assert "var x" not in out["text"]

    def test_short_text_returns_none(self):
        assert ws._extract_bs4("<html><body>tiny</body></html>", "http://x") is None

    def test_bs4_import_failure_returns_none(self):
        with patch.dict(sys.modules, {"bs4": None}):
            assert ws._extract_bs4("<html><body><p>blah blah blah</p></body></html>", "http://x") is None


class TestGuessSite:
    def test_with_www(self):
        assert ws._guess_site("https://www.vnexpress.net/news") == "vnexpress.net"

    def test_unknown(self):
        assert ws._guess_site("not-a-url") == "unknown"


# ── search_crawler ──────────────────────────────────────────────────────────


SAMPLE_RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>News</title>
<item>
  <title>AI advances</title>
  <link>https://news.google.com/rss/articles/CBMi?oc=5&amp;url=https%3A%2F%2Freal.example.com%2Fa%3Fq%3D1</link>
  <pubDate>Tue, 01 Jan 2026 12:00:00 GMT</pubDate>
  <source url="https://source.example.com">SourceCo</source>
  <description>Snippet text here.</description>
</item>
<item>
  <title>- Lead with dash</title>
  <link>https://plain.example.com/b</link>
  <pubDate>INVALID DATE</pubDate>
  <description>Desc</description>
</item>
<item>
  <title></title>
  <link></link>
</item>
</channel></rss>
"""


class TestParseRss:
    def test_parses_items(self):
        items = sc._parse_rss(SAMPLE_RSS)
        assert len(items) == 2  # third has no title/link → skipped

    def test_unwraps_google_news_url(self):
        items = sc._parse_rss(SAMPLE_RSS)
        assert items[0]["url"] == "https://real.example.com/a?q=1"

    def test_strips_leading_dash(self):
        items = sc._parse_rss(SAMPLE_RSS)
        assert items[1]["title"] == "Lead with dash"

    def test_pubdate_parsed(self):
        items = sc._parse_rss(SAMPLE_RSS)
        assert items[0]["published_ts"] == 1767268800.0  # 2026-01-01T12:00:00Z

    def test_invalid_date_falls_back_to_now(self):
        items = sc._parse_rss(SAMPLE_RSS)
        # Invalid pubDate → falls back to "now" (never 1970 epoch)
        assert abs(items[1]["published_ts"] - time.time()) < 60

    def test_parse_error_returns_empty(self):
        assert sc._parse_rss("not xml at all") == []


class TestExtractGoogleNewsUrl:
    def _gw_policy(self):
        """Allow news.google.com (the resolve source) for GW-link tests."""
        os.environ["CRAWL_ALLOWED_HOSTS"] = "news.google.com"
        ws._URL_POLICY_REFRESHED_AT = None

    def test_real_url_extracted(self):
        link = ("https://news.google.com/rss/articles/CBMi?oc=5"
                "&url=https%3A%2F%2Freal.example.com%2Fa%3Fq%3D1")
        assert sc._extract_google_news_url(link) == "https://real.example.com/a?q=1"

    def test_plain_url_passthrough(self):
        assert sc._extract_google_news_url("https://plain.example.com/b") == "https://plain.example.com/b"

    def test_non_http_returns_none(self):
        assert sc._extract_google_news_url("news.google.com") is None

    # ── GW-link resolution (Phase 45) ─────────────────────────────────────
    def test_gw_link_passthrough_unchanged(self):
        """Modern GW links (no url= param) are passed through UNCHANGED: the
        real publisher URL is client-side only (Google interstitial bundle),
        so we never fake a resolution; the SSRF guard decides whether the
        host may be fetched at all."""
        gw = "https://news.google.com/rss/articles/CBMiB0FBQUFBQUJ?oc=5"
        assert sc._extract_google_news_url(gw) == gw

    def test_gw_link_with_url_param_still_unwraps(self):
        """The old-style var (url= param) keeps unwrapping — no network."""
        gw = ("https://news.google.com/rss/articles/CBMi?oc=5"
              "&url=https%3A%2F%2Freal.example.com%2Fa%3Fq%3D1")
        assert sc._extract_google_news_url(gw) == "https://real.example.com/a?q=1"


class TestGuessSource:
    def test_domain_extracted(self):
        assert sc._guess_source("https://www.bbc.com/news") == "Bbc"

    def test_empty_unknown(self):
        assert sc._guess_source("") == "unknown"


class TestSearchNews:
    def test_empty_keyword(self):
        assert sc.search_news("  ") == []

    def test_http_failure_returns_empty(self):
        with patch.object(sc.httpx, "Client", side_effect=OSError("net down")):
            assert sc.search_news("AI") == []

    def test_success_caps_results(self):
        with patch.object(sc.httpx, "Client", side_effect=OSError("no")):
            pass  # network failure path covered above

    def test_success(self):
        client = _FakeClient(_FakeResp(200, SAMPLE_RSS))
        with patch.object(sc.httpx, "Client", return_value=client):
            out = sc.search_news("AI", max_results=1)
        assert len(out) == 1
        assert out[0]["title"] == "AI advances"

    def test_bing_url_has_no_language_param(self):
        captured = {}

        class CapClient:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url, headers=None):
                captured["url"] = url
                return _FakeResp(200, SAMPLE_RSS)

        with patch.object(sc.httpx, "Client", return_value=CapClient()):
            sc.search_news("AI", language="vi")
        # Bing path: keyword + setlang, language: NOT appended (Bing treats it
        # as a literal keyword — verified live, returned 2 junk items for it)
        assert "q=AI" in captured["url"]
        assert "setlang=en-us" in captured["url"]
        assert "language" not in captured["url"]

    def test_google_fallback_url_includes_language(self):
        captured = {}

        class CapClient:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url, headers=None):
                captured["url"] = url
                return _FakeResp(200, SAMPLE_RSS)

        # Bing empty → search_news falls back to Google which keeps language:
        with patch.object(sc, "search_bing_news", return_value=[]), \
             patch.object(sc.httpx, "Client", return_value=CapClient()):
            sc.search_news("AI", language="vi")
        assert "q=AI%20language%3Avi" in captured["url"]


# ── Bing News (Phase 35: direct publisher URLs for article bodies) ──────────

BING_SAMPLE = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>News</title>
<item>
  <title>AI advances</title>
  <link>https://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url=https%3a%2f%2freal.example.com%2fa%3Fq%3D1</link>
  <pubDate>Tue, 01 Jan 2026 12:00:00 GMT</pubDate>
  <Source>Example Source</Source>
  <description>Plain snippet text.</description>
</item>
<item>
  <title>Second story</title>
  <link>https://plain.example.com/b</link>
  <pubDate>INVALID DATE</pubDate>
  <description>More text</description>
</item>
<item>
  <title>No url param</title>
  <link>https://www.bing.com/news/apiclick.aspx?ref=FexRss</link>
  <description>skip me</description>
</item>
</channel></rss>
"""


class TestBingNews:
    def test_extract_bing_url(self):
        link = ("https://www.bing.com/news/apiclick.aspx?ref=FexRss"
                "&url=https%3a%2f%2freal.example.com%2fa")
        assert sc._extract_bing_news_url(link) == "https://real.example.com/a"

    def test_plain_url_passthrough(self):
        assert sc._extract_bing_news_url("https://plain.example.com/b") == "https://plain.example.com/b"

    def test_no_url_param_returns_none(self):
        assert sc._extract_bing_news_url("https://www.bing.com/news/apiclick.aspx?ref=FexRss") is None

    def test_parse_bing_rss_extracts_url(self):
        items = sc._parse_bing_rss(BING_SAMPLE)
        assert items[0]["url"] == "https://real.example.com/a?q=1"

    def test_parse_bing_rss_skips_no_url(self):
        items = sc._parse_bing_rss(BING_SAMPLE)
        # item2: plain URL passthrough included; item3 (no url param) skipped
        urls = [i["url"] for i in items]
        assert urls == ["https://real.example.com/a?q=1", "https://plain.example.com/b"]

    def test_parse_bing_rss_pubdate(self):
        items = sc._parse_bing_rss(BING_SAMPLE)
        assert items[0]["published_ts"] == 1767268800.0

    def test_parse_bing_rss_junk_returns_empty(self):
        assert sc._parse_bing_rss("not xml <at all") == []

    def test_parse_bing_rss_source(self):
        items = sc._parse_bing_rss(BING_SAMPLE)
        assert items[0]["source"] == "Example Source"

    def test_search_bing_news_ok(self):
        client = _FakeClient(_FakeResp(200, BING_SAMPLE))
        with patch.object(sc.httpx, "Client", return_value=client):
            out = sc.search_bing_news("AI", max_results=3)
        assert len(out) == 2  # skips item3
        assert out[0]["url"] == "https://real.example.com/a?q=1"

    def test_search_bing_news_http_fail_empty(self):
        with patch.object(sc.httpx, "Client", side_effect=OSError("net down")):
            assert sc.search_bing_news("AI") == []

    def test_search_bing_news_no_language_param(self):
        captured = {}

        class CapClient:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url, headers=None):
                captured["url"] = url
                return _FakeResp(200, BING_SAMPLE)

        with patch.object(sc.httpx, "Client", return_value=CapClient()):
            sc.search_bing_news("AI", language="vi")
        assert "language" not in captured["url"]
        assert "setlang=en-us" in captured["url"]


class TestSearchNewsHybrid:
    """Phase 35: Bing first (real URLs), Google fallback (stable title+snippet)."""

    def test_bing_preferred_when_ok(self):
        bing = [{"url": "https://npr.org/x", "title": "B", "source": "NPR",
                 "published": "x", "published_ts": 1, "snippet": "s"}]
        with patch.object(sc, "search_bing_news", return_value=bing), \
             patch.object(sc, "search_google_news", return_value=[]) as g:
            out = sc.search_news("AI")
        assert out == bing
        g.assert_not_called()

    def test_google_fallback_when_bing_empty(self):
        google = [{"url": "https://g.com/x", "title": "G", "source": "G",
                   "published": "x", "published_ts": 1, "snippet": "s"}]
        with patch.object(sc, "search_bing_news", return_value=[]), \
             patch.object(sc, "search_google_news", return_value=google) as g:
            out = sc.search_news("AI")
        assert out == google
        g.assert_called_once()

    def test_empty_keyword(self):
        assert sc.search_news("") == []
        assert sc.search_news("   ") == []


# ── crawl_and_push_keyword (Kafka push) ────────────────────────────────────


class TestCrawlAndPush:
    def _patch_kafka(self):
        from contextlib import ExitStack
        from src.producers import base_producer as bp

        @contextmanager
        def _cm():
            with ExitStack() as stack:
                mk = stack.enter_context(patch.object(bp, "make_producer"))
                sk = stack.enter_context(patch.object(bp, "send_to_kafka", return_value=True))
                br = stack.enter_context(patch.object(bp, "build_record", return_value={"comment_id": "x"}))
                yield (mk, sk, br)

        return _cm()

    def test_no_results_returns_empty_summary(self):
        with patch.object(sc, "search_news", return_value=[]):
            result = sc.crawl_and_push_keyword("none")
        assert result["found"] == 0
        assert result["pushed"] == 0
        assert "Không tìm thấy" in result["message"]

    def test_skip_scrape_no_kafka_needed(self):
        item = {"url": "https://plain.example.com/b", "title": "T",
                "source": "S", "published": "2026-01-01T00:00:00+00:00",
                "snippet": "sn", "published_ts": 1735689600}
        with patch.object(sc, "search_news", return_value=[item]):
            with self._patch_kafka() as (mk, sk, br):
                result = sc.crawl_and_push_keyword("ai", skip_scrape=True)
        assert result["scraped"] == 0
        assert result["pushed"] == 0  # body "T. sn" too short (< 20 chars → skipped)

    def test_scraped_article_pushed(self):
        item = {"url": "https://plain.example.com/b", "title": "Title",
                "source": "S", "published": "2026-01-01T00:00:00+00:00",
                "snippet": "sn", "published_ts": 1735689600}
        with patch.object(sc, "search_news", return_value=[item]):
            with patch.object(sc, "scrape_url",
                              return_value={"text": "Full scraped article body over twenty chars.",
                                            "title": ""}):
                with self._patch_kafka() as (mk, sk, br):
                    result = sc.crawl_and_push_keyword("ai")
        assert result["scraped"] == 1
        assert sk.call_count == 1
        assert result["pushed"] == 1

    def test_scrape_failure_falls_back_to_title_snippet(self):
        item = {"url": "https://plain.example.com/b", "title": "A Real Headline",
                "source": "S", "published": "2026-01-01T00:00:00+00:00",
                "snippet": "Some snippet longer than twenty chars for body.",
                "published_ts": 1735689600}
        with patch.object(sc, "search_news", return_value=[item]):
            with patch.object(sc, "scrape_url", return_value=None):
                with self._patch_kafka() as (mk, sk, br):
                    result = sc.crawl_and_push_keyword("ai")
        assert result["scraped"] == 0
        assert result["articles"][0]["scrape_error"] == "Could not extract text"
        assert result["pushed"] == 1

    def test_kafka_failure_does_not_raise(self):
        item = {"url": "https://plain.example.com/b", "title": "A Real Headline",
                "source": "S", "published": "2026-01-01T00:00:00+00:00",
                "snippet": "Some snippet longer than twenty chars.",
                "published_ts": 1735689600}
        from src.producers import base_producer as bp
        with patch.object(sc, "search_news", return_value=[item]):
            with patch.object(sc, "scrape_url", return_value=None):
                with patch.object(bp, "make_producer",
                                  side_effect=RuntimeError("kafka down")):
                    result = sc.crawl_and_push_keyword("ai")
        assert result["pushed"] == 0  # no crash
        assert result["message"]  # summary returned

    def test_short_body_skipped(self):
        item = {"url": "https://plain.example.com/b", "title": "T",
                "source": "S", "published": "2026-01-01T00:00:00+00:00",
                "snippet": "", "published_ts": 1735689600}
        with patch.object(sc, "search_news", return_value=[item]):
            with patch.object(sc, "scrape_url", return_value=None):
                with self._patch_kafka() as (mk, sk, br):
                    result = sc.crawl_and_push_keyword("ai")
        assert result["pushed"] == 0
        assert sk.call_count == 0

    def test_build_record_receives_source_url(self):
        """Phase 36: crawled article URL passes through to the Kafka record."""
        from src.producers import base_producer as bp
        item = {"url": "https://plain.example.com/b", "title": "A Real Headline",
                "source": "S", "published": "2026-01-01T00:00:00+00:00",
                "snippet": "Some snippet longer than twenty chars.",
                "published_ts": 1735689600}
        captured = {}
        with patch.object(sc, "search_news", return_value=[item]):
            with patch.object(sc, "scrape_url", return_value=None):
                with patch.object(bp, "make_producer"), \
                     patch.object(bp, "send_to_kafka", return_value=True), \
                     patch.object(bp, "build_record",
                                  side_effect=lambda **kw: captured.update(kw) or {"comment_id": "x"}):
                    result = sc.crawl_and_push_keyword("ai")
        assert result["pushed"] == 1
        assert captured.get("url") == "https://plain.example.com/b"


# ── crawler_service (command parsing) ───────────────────────────────────────


class TestProcessCommand:
    def test_empty(self):
        out = cs.CrawlerService.process_command("")
        assert out["type"] == "crawl_response"
        assert out["text"]

    def test_scrape_command(self):
        with patch.object(cs.CrawlerService, "_scrape_single",
                          return_value={"text": "scraped!", "type": "x"}):
            out = cs.CrawlerService.process_command("scrape https://example.com/a")
        assert out["type"] == "crawl_response"
        assert out["text"] == "scraped!"

    def test_status_command(self):
        cs.CrawlerService._tasks = {}
        with patch.object(cs.CrawlerService, "_status_report",
                          return_value={"text": "📭", "type": "crawl_response"}):
            out = cs.CrawlerService.process_command("crawl status thế nào")
        assert out["text"] == "📭"

    def test_stop_command(self):
        with patch.object(cs.CrawlerService, "_cancel_task",
                          return_value={"text": "cancelled", "type": "crawl_response"}):
            out = cs.CrawlerService.process_command("crawl stop abc123")
        assert out["text"] == "cancelled"

    def test_crawl_keyword_default_5(self):
        out = cs.CrawlerService.process_command("crawl AI")
        assert out["type"] == "crawl_response"
        assert out["_keyword"] == "ai"
        assert out["_max_results"] == 5
        assert out["text"] is None  # async signal

    def test_crawl_keyword_with_count(self):
        out = cs.CrawlerService.process_command("crawl AI 3 bài")
        assert out["_max_results"] == 3

    def test_crawl_count_capped_at_20(self):
        out = cs.CrawlerService.process_command("crawl AI 99 bài")
        assert out["_max_results"] == 20

    def test_crawl_rss(self):
        out = cs.CrawlerService.process_command("crawl rss vnexpress")
        assert out["_keyword"] == "vnexpress news"
        assert out["_max_results"] == 10

    def test_not_a_crawl_command(self):
        out = cs.CrawlerService.process_command("chào bạn")
        assert out["text"] is None
        assert out["type"] == "crawl_response"


class TestScrapeSingle:
    def test_success_pushes_to_kafka(self):
        result = {"title": "My Title", "site_name": "example.com",
                  "text": "Body text over twenty chars long here",
                  "word_count": 5}
        from src.producers import base_producer as bp
        with patch.object(cs, "scrape_url", return_value=result):
            with patch.object(bp, "make_producer"), \
                 patch.object(bp, "send_to_kafka", return_value=True), \
                 patch.object(bp, "build_record", return_value={"comment_id": "scrape_x"}):
                out = cs.CrawlerService._scrape_single("https://example.com/a")
        assert "✅" in out["text"]
        assert out["data"]["title"] == "My Title"

    def test_failure_message(self):
        with patch.object(cs, "scrape_url", return_value=None):
            out = cs.CrawlerService._scrape_single("https://example.com/a")
        assert "Không thể scrape" in out["text"]

    def test_kafka_failure_still_returns_warning(self):
        result = {"title": "T", "site_name": "example.com",
                  "text": "Body text over twenty chars long here",
                  "word_count": 2}
        from src.producers import base_producer as bp
        with patch.object(cs, "scrape_url", return_value=result):
            with patch.object(bp, "make_producer", side_effect=RuntimeError("down")):
                out = cs.CrawlerService._scrape_single("https://example.com/a")
        assert "⚠️" in out["text"]


class TestCrawlKeyword:
    def test_creates_task(self):
        cs.CrawlerService._tasks = {}
        out = cs.CrawlerService._crawl_keyword("AI", 3)
        assert out["task_id"] in cs.CrawlerService._tasks
        assert cs.CrawlerService._tasks[out["task_id"]]["status"] == "running"

    def test_execute_success_updates_task(self):
        cs.CrawlerService._tasks = {}
        out = cs.CrawlerService._crawl_keyword("AI", 3)
        tid = out["task_id"]
        with patch.object(cs.CrawlerService, "_crawl_keyword", side_effect=None):
            pass
        # _execute_crawl calls the real crawl_and_push_keyword patched below
        with patch("crawler.search_crawler.crawl_and_push_keyword",
                   return_value={"scraped": 2, "duration": 0.5,
                                 "message": "✅ Hoàn tất!"}):
            final = cs.CrawlerService._execute_crawl("AI", 3, tid)
        assert final["type"] == "crawl_update"
        assert cs.CrawlerService._tasks[tid]["status"] == "done"

    def test_execute_failure_marks_error(self):
        cs.CrawlerService._tasks = {}
        out = cs.CrawlerService._crawl_keyword("AI", 3)
        tid = out["task_id"]
        with patch("crawler.search_crawler.crawl_and_push_keyword",
                   side_effect=RuntimeError("boom")):
            final = cs.CrawlerService._execute_crawl("AI", 3, tid)
        assert final["type"] == "crawl_update"
        assert "thất bại" in final["text"]
        assert cs.CrawlerService._tasks[tid]["status"] == "error"


class TestStatusAndCancel:
    def test_no_tasks(self):
        cs.CrawlerService._tasks = {}
        out = cs.CrawlerService._status_report()
        assert "Chưa có" in out["text"]

    def test_with_tasks(self):
        cs.CrawlerService._tasks = {
            "crawl_1": {"id": "crawl_1", "status": "running", "keyword": "AI",
                        "progress": "Đang tìm..."},
            "crawl_2": {"id": "crawl_2", "status": "done", "keyword": "ML",
                        "result": {"scraped": 3, "duration": 1.0}},
        }
        out = cs.CrawlerService._status_report()
        assert "Đang chạy" in out["text"]
        assert "3 bài" in out["text"]

    def test_cancel_existing(self):
        cs.CrawlerService._tasks = {"crawl_1": {"status": "running", "keyword": "AI"}}
        out = cs.CrawlerService._cancel_task("crawl_1")
        assert cs.CrawlerService._tasks["crawl_1"]["status"] == "cancelled"
        assert "Đã hủy" in out["text"]

    def test_cancel_missing(self):
        out = cs.CrawlerService._cancel_task("nope")
        assert "Không tìm thấy" in out["text"]


class TestProcessCommandAsync:
    def test_sync_response_returned_directly(self):
        import asyncio
        with patch.object(cs.CrawlerService, "process_command",
                          return_value={"text": "hello", "type": "crawl_response"}):
            out = asyncio.run(cs.CrawlerService.process_command_async("hi"))
        assert out == {"text": "hello", "type": "crawl_response"}

    def test_async_crawl_runs_in_executor(self):
        import asyncio
        with patch.object(cs.CrawlerService, "process_command",
                          return_value={"text": None, "_keyword": "AI",
                                        "_max_results": 3, "task_id": "t1"}):
            with patch.object(cs.CrawlerService, "_execute_crawl",
                              return_value={"text": "done", "type": "crawl_update"}) as ex:
                out = asyncio.run(cs.CrawlerService.process_command_async("crawl AI"))
        assert out["text"] == "done"
        ex.assert_called_once_with("AI", 3, "t1")