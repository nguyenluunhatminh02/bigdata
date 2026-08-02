"""
Bulk Vietnamese corpus crawler — RSS discovery + full-text extraction.

Fetches article links from a large list of Vietnamese news RSS feeds,
extracts clean text with trafilatura (BeautifulSoup fallback), filters
Vietnamese-only content, and writes gzip-compressed JSONL shards
(one file per worker, named by UTC date).

Features:
    * SQLite checkpointing — resume-safe, URL-level dedup across runs
    * Per-domain rate limiting with configurable delay
    * Retries with backoff for transient HTTP errors
    * Graceful Ctrl+C shutdown (state is committed before exit)
    * Optional caps: --max-articles / --max-mb

Usage:
    python scripts/vn_corpus_crawler.py --out-dir data/vn_corpus --workers 8
    python scripts/vn_corpus_crawler.py --out-dir data/vn_corpus --max-articles 100
    python scripts/vn_corpus_crawler.py --out-dir data/vn_corpus --feeds-file my_feeds.txt
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import logging
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup

# Ensure scripts/ on sys.path so `vn_text_clean` imports from any CWD
_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)

from vn_text_clean import clean_vn_text  # noqa: E402

log = logging.getLogger("vn_corpus_crawler")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

# ── Vietnamese news RSS feeds: (name, url) ───────────────────────────────────
RSS_FEEDS: list[tuple[str, str]] = [
    # VnExpress
    ("vnexpress_tin_moi",     "https://vnexpress.net/rss/tin-moi-nhat.rss"),
    ("vnexpress_thoi_su",     "https://vnexpress.net/rss/thoi-su.rss"),
    ("vnexpress_the_gioi",    "https://vnexpress.net/rss/the-gioi.rss"),
    ("vnexpress_kinh_doanh",  "https://vnexpress.net/rss/kinh-doanh.rss"),
    ("vnexpress_giao_duc",    "https://vnexpress.net/rss/giao-duc.rss"),
    ("vnexpress_suc_khoe",    "https://vnexpress.net/rss/suc-khoe.rss"),
    ("vnexpress_the_thao",    "https://vnexpress.net/rss/the-thao.rss"),
    ("vnexpress_giai_tri",    "https://vnexpress.net/rss/giai-tri.rss"),
    ("vnexpress_cong_nghe",   "https://vnexpress.net/rss/cong-nghe.rss"),
    ("vnexpress_doi_song",    "https://vnexpress.net/rss/doi-song.rss"),
    # Dân trí
    ("dantri_trang_chu",      "https://dantri.com.vn/rss/trangchu.rss"),
    ("dantri_su_kien",        "https://dantri.com.vn/rss/su-kien.rss"),
    ("dantri_xa_hoi",         "https://dantri.com.vn/rss/xa-hoi.rss"),
    ("dantri_the_gioi",       "https://dantri.com.vn/rss/the-gioi.rss"),
    ("dantri_kinh_doanh",     "https://dantri.com.vn/rss/kinh-doanh.rss"),
    ("dantri_giao_duc",       "https://dantri.com.vn/rss/giao-duc.rss"),
    ("dantri_suc_khoe",       "https://dantri.com.vn/rss/suc-khoe.rss"),
    ("dantri_cong_nghe",      "https://dantri.com.vn/rss/cong-nghe.rss"),
    ("dantri_giai_tri",       "https://dantri.com.vn/rss/giai-tri.rss"),
    ("dantri_the_thao",       "https://dantri.com.vn/rss/the-thao.rss"),
    # Tuổi Trẻ
    ("tuoitre_tin_moi",       "https://tuoitre.vn/rss/tin-moi-nhat.rss"),
    ("tuoitre_thoi_su",       "https://tuoitre.vn/rss/thoi-su.rss"),
    ("tuoitre_the_gioi",      "https://tuoitre.vn/rss/the-gioi.rss"),
    ("tuoitre_kinh_doanh",    "https://tuoitre.vn/rss/kinh-doanh.rss"),
    ("tuoitre_giao_duc",      "https://tuoitre.vn/rss/giao-duc.rss"),
    ("tuoitre_suc_khoe",      "https://tuoitre.vn/rss/suc-khoe.rss"),
    ("tuoitre_the_thao",      "https://tuoitre.vn/rss/the-thao.rss"),
    ("tuoitre_giai_tri",      "https://tuoitre.vn/rss/giai-tri.rss"),
    ("tuoitre_cong_nghe",     "https://tuoitre.vn/rss/cong-nghe.rss"),
    ("tuoitre_phap_luat",     "https://tuoitre.vn/rss/phap-luat.rss"),
    # Thanh Niên
    ("thanhnien_home",        "https://thanhnien.vn/rss/home.rss"),
    ("thanhnien_thoi_su",     "https://thanhnien.vn/rss/thoi-su.rss"),
    ("thanhnien_the_gioi",    "https://thanhnien.vn/rss/the-gioi.rss"),
    ("thanhnien_kinh_doanh",  "https://thanhnien.vn/rss/kinh-doanh.rss"),
    ("thanhnien_cong_nghe",   "https://thanhnien.vn/rss/cong-nghe.rss"),
    ("thanhnien_giao_duc",    "https://thanhnien.vn/rss/giao-duc.rss"),
    ("thanhnien_suc_khoe",    "https://thanhnien.vn/rss/suc-khoe.rss"),
    ("thanhnien_the_thao",    "https://thanhnien.vn/rss/the-thao.rss"),
    ("thanhnien_giai_tri",    "https://thanhnien.vn/rss/giai-tri.rss"),
    # Zing News
    ("zingnews_home",         "https://zingnews.vn/rss/home.rss"),
    ("zingnews_the_gioi",     "https://zingnews.vn/rss/the-gioi.rss"),
    ("zingnews_kinh_doanh",   "https://zingnews.vn/rss/kinh-doanh-tai-chinh.rss"),
    ("zingnews_cong_nghe",    "https://zingnews.vn/rss/cong-nghe.rss"),
    ("zingnews_giao_duc",     "https://zingnews.vn/rss/giao-duc.rss"),
    ("zingnews_suc_khoe",     "https://zingnews.vn/rss/suc-khoe.rss"),
    ("zingnews_the_thao",     "https://zingnews.vn/rss/the-thao.rss"),
    ("zingnews_giai_tri",     "https://zingnews.vn/rss/giai-tri.rss"),
    # VietnamNet
    ("vietnamnet_home",       "https://vietnamnet.vn/rss/home.rss"),
    ("vietnamnet_thoi_su",    "https://vietnamnet.vn/rss/thoi-su.rss"),
    ("vietnamnet_the_gioi",   "https://vietnamnet.vn/rss/the-gioi.rss"),
    ("vietnamnet_kinh_doanh", "https://vietnamnet.vn/rss/kinh-doanh.rss"),
    ("vietnamnet_cong_nghe",  "https://vietnamnet.vn/rss/cong-nghe.rss"),
    ("vietnamnet_giao_duc",   "https://vietnamnet.vn/rss/giao-duc.rss"),
    ("vietnamnet_suc_khoe",   "https://vietnamnet.vn/rss/suc-khoe.rss"),
    ("vietnamnet_the_thao",   "https://vietnamnet.vn/rss/the-thao.rss"),
    ("vietnamnet_giai_tri",   "https://vietnamnet.vn/rss/giai-tri.rss"),
    # Kinh tế / công nghệ / đời sống
    ("cafef_trang_chu",       "https://cafef.vn/rss/trang-chu.rss"),
    ("cafef_chung_khoan",     "https://cafef.vn/rss/thi-truong-chung-khoan.rss"),
    ("cafef_bat_dong_san",    "https://cafef.vn/rss/bat-dong-san.rss"),
    ("cafebiz_trang_chu",     "https://cafebiz.vn/rss/trang-chu.rss"),
    ("kenh14_home",           "https://kenh14.vn/rss/home.rss"),
    ("kenh14_tin_tuc",        "https://kenh14.vn/rss/tin-tuc.rss"),
    ("kenh14_cong_nghe",      "https://kenh14.vn/rss/cong-nghe.rss"),
    ("kenh14_giai_tri",       "https://kenh14.vn/rss/giai-tri.rss"),
    ("genk_home",             "https://genk.vn/rss/home.rss"),
    ("genk_smartphone",       "https://genk.vn/rss/smartphone.rss"),
    ("genk_game",             "https://genk.vn/rss/game.rss"),
    # Tổng hợp khác
    ("vtcnews_trang_chu",     "https://vtcnews.vn/rss/trang-chu.rss"),
    ("vietnamplus_thoi_su",   "https://www.vietnamplus.vn/rss/thoi-su.rss"),
    ("vietnamplus_the_gioi",  "https://www.vietnamplus.vn/rss/the-gioi.rss"),
    ("vietnamplus_kinh_te",   "https://www.vietnamplus.vn/rss/kinh-te.rss"),
    ("vietnamplus_van_hoa",   "https://www.vietnamplus.vn/rss/van-hoa.rss"),
]

# ── Sitemaps (article archives, thousands of URLs) ──────────────────────────
# Sitemap indexes point to per-section/per-month sitemaps full of article URLs.
# VnExpress is excluded: its per-day sitemaps redirect (302) for non-Google bots.
SITEMAPS: list[tuple[str, str]] = [
    ("thanhnien",    "https://thanhnien.vn/sitemap.xml"),
    ("vietnamnet",   "https://vietnamnet.vn/sitemap.xml"),
    ("cafef",        "https://cafef.vn/sitemap.xml"),
    ("kenh14",       "https://kenh14.vn/sitemap.xml"),
    ("vtcnews",      "https://vtcnews.vn/sitemap.xml"),
    ("vietnamplus",  "https://www.vietnamplus.vn/sitemap.xml"),
]

# URL path fragment that identifies an article page (skip category/index pages)
ARTICLE_HINT = re.compile(
    r"/(?:[a-z0-9-]+-)?\d{6,}\.(?:html?|htm)$|[a-z0-9-]{40,}\.(?:html?|htm)$",
    re.IGNORECASE,
)

MIN_TEXT = 300          # skip pages with too little text
MAX_TEXT = 30_000       # truncate very long pages
POLL_INTERVAL = 120     # seconds between RSS re-polls
STATS_INTERVAL = 30     # seconds between progress logs
MAX_RETRIES = 3

VIETNAMESE_RE = re.compile(
    r"[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩị"
    r"òóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]"
)


def _is_vietnamese(text: str) -> bool:
    return len(VIETNAMESE_RE.findall(text)) >= 5


def _extract_text(html: str, url: str) -> str:
    """Extract clean article text: trafilatura first, BeautifulSoup fallback."""
    try:
        import trafilatura

        out = trafilatura.extract(
            html,
            url=url,
            output_format="dict",
            include_comments=False,
            include_tables=False,
            favor_precision=True,
        )
        if out and out.get("text"):
            return out["text"].strip()
    except Exception:
        pass

    try:
        soup = BeautifulSoup(html, "lxml")
        for tag in soup.find_all(["script", "style", "nav", "footer", "header", "aside", "form"]):
            tag.decompose()
        node = soup.find("article") or soup.find("main") or soup.find("body")
        text = (node or soup).get_text("\n", strip=True)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        return text.strip()
    except Exception:
        return ""


def _parse_pubdate(raw: str) -> float:
    try:
        return parsedate_to_datetime(raw).timestamp()
    except Exception:
        return time.time()


def _parse_feed(xml_text: str, default_source: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return items
    for item in root.iter("item"):
        link = item.findtext("link", "").strip()
        title = item.findtext("title", "").strip()
        if not link or not link.startswith("http"):
            continue
        source = item.findtext("source", "").strip() or default_source
        items.append({
            "url": link,
            "title": title[:300],
            "source": source[:100],
            "published_ts": _parse_pubdate(item.findtext("pubDate", "") or ""),
        })
    return items


class Checkpoint:
    """SQLite URL + content-hash dedup across runs. Batched writes."""

    def __init__(self, db_path: Path) -> None:
        self._lock = asyncio.Lock()
        self._conn = sqlite3.connect(str(db_path))
        self._conn.execute("CREATE TABLE IF NOT EXISTS seen (url TEXT PRIMARY KEY)")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS seen_text (text_hash TEXT PRIMARY KEY)"
        )
        self._conn.commit()
        self._pending: list[str] = []
        self._pending_hash: list[str] = []

    async def is_seen(self, url: str) -> bool:
        async with self._lock:
            row = self._conn.execute("SELECT 1 FROM seen WHERE url=?", (url,)).fetchone()
            return row is not None

    async def is_text_seen(self, text_hash: str) -> bool:
        async with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM seen_text WHERE text_hash=?", (text_hash,)
            ).fetchone()
            return row is not None

    async def mark(self, url: str) -> None:
        async with self._lock:
            self._pending.append(url)
            if len(self._pending) >= 200:
                self._flush()

    async def mark_text(self, text_hash: str) -> None:
        async with self._lock:
            self._pending_hash.append(text_hash)
            if len(self._pending_hash) >= 200:
                self._flush()

    def _flush(self) -> None:
        if self._pending:
            self._conn.executemany(
                "INSERT OR IGNORE INTO seen (url) VALUES (?)",
                [(u,) for u in self._pending],
            )
            self._pending.clear()
        if self._pending_hash:
            self._conn.executemany(
                "INSERT OR IGNORE INTO seen_text (text_hash) VALUES (?)",
                [(h,) for h in self._pending_hash],
            )
            self._pending_hash.clear()
        self._conn.commit()

    def close(self) -> None:
        self._flush()
        self._conn.close()


class Stats:
    def __init__(self) -> None:
        self.found = 0
        self.crawled = 0
        self.written = 0
        self.errors = 0
        self.skipped_lang = 0
        self.skipped_short = 0
        self.dup_text = 0
        self.bytes_written = 0
        self.t0 = time.time()

    def rate(self) -> float:
        elapsed = max(time.time() - self.t0, 1e-9)
        return self.written / elapsed

    def summary(self) -> str:
        mb = self.bytes_written / (1024 * 1024)
        return (
            f"crawled={self.crawled} written={self.written} ({mb:.1f} MB) "
            f"lang_skip={self.skipped_lang} short_skip={self.skipped_short} "
            f"dup={self.dup_text} errors={self.errors} "
            f"rate={self.rate():.2f} art/s"
        )


async def fetch_feed(client: httpx.AsyncClient, name: str, url: str) -> list[dict[str, Any]]:
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        return _parse_feed(resp.text, name)
    except Exception as exc:
        log.warning("Feed %s (%s) failed: %s", name, url, exc)
        return []


async def fetch_sitemap(client: httpx.AsyncClient, url: str) -> list[str]:
    """Fetch a sitemap with 429 backoff; returns child or article URLs."""
    for attempt in range(3):
        try:
            resp = await client.get(url)
            if resp.status_code == 429:
                await asyncio.sleep(5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return _parse_sitemap(resp.text)
        except Exception as exc:
            log.warning("Sitemap %s failed: %s", url, exc)
            return []
    return []


def _parse_sitemap(xml_text: str) -> list[str]:
    """Parse sitemap index (child <loc>) or urlset (<loc> article URLs)."""
    urls: list[str] = []
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return urls
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    for loc in root.findall(".//sm:loc", ns):
        val = (loc.text or "").strip()
        if val.startswith("http"):
            urls.append(val)
    return urls


async def sitemap_discover(
    client: httpx.AsyncClient,
    queue: asyncio.Queue,
    ckpt: Checkpoint,
    stats: Stats,
    stop: asyncio.Event,
    max_sub: int = 60,
) -> int:
    """Crawl sitemap indexes and enqueue article URLs (archive discovery).

    Returns the number of new URLs enqueued.
    """
    added = 0
    for site, sitemap_url in SITEMAPS:
        if stop.is_set():
            break
        try:
            subs = await fetch_sitemap(client, sitemap_url)
        except Exception:
            continue
        if not subs:
            continue

        # Sitemap index → first N child sitemaps (skip pagination noise)
        for sub in subs[:max_sub]:
            if stop.is_set():
                break
            await asyncio.sleep(0.5)  # politeness between sitemap fetches
            locs = await fetch_sitemap(client, sub)
            for loc in locs:
                if not ARTICLE_HINT.search(loc):
                    continue
                if await ckpt.is_seen(loc):
                    continue
                await ckpt.mark(loc)
                await queue.put({
                    "url": loc,
                    "title": "",
                    "source": site,
                    "published_ts": 0.0,
                })
                added += 1
        log.info("Sitemap %s: %d new URLs", site, added)
    return added


async def crawl_worker(
    worker_id: int,
    queue: asyncio.Queue,
    out_dir: Path,
    delay: float,
    ckpt: Checkpoint,
    stats: Stats,
    stop: asyncio.Event,
) -> None:
    shard = out_dir / (
        f"shard_{datetime.now(timezone.utc):%Y%m%d}_w{worker_id:02d}.jsonl.gz"
    )
    domain_last: dict[str, float] = {}
    timeout = httpx.Timeout(20.0, connect=10.0)
    last_stats = time.time()

    with gzip.open(shard, "wt", encoding="utf-8") as fh:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": UA},
        ) as client:
            while not stop.is_set():
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if item is None:
                    break

                url = item["url"]
                domain = urlparse(url).netloc or "unknown"

                now = time.time()
                wait = delay - (now - domain_last.get(domain, 0.0))
                if wait > 0:
                    await asyncio.sleep(wait)
                domain_last[domain] = time.time()

                html = None
                for attempt in range(MAX_RETRIES):
                    try:
                        resp = await client.get(url)
                        resp.raise_for_status()
                        html = resp.text
                        break
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code in (403, 429, 451):
                            break
                        if attempt == MAX_RETRIES - 1:
                            stats.errors += 1
                        else:
                            await asyncio.sleep(1.0 * (attempt + 1))
                    except Exception:
                        if attempt == MAX_RETRIES - 1:
                            stats.errors += 1
                        else:
                            await asyncio.sleep(1.0 * (attempt + 1))
                stats.crawled += 1

                if html:
                    text = _extract_text(html, url)
                    if len(text) < MIN_TEXT:
                        stats.skipped_short += 1
                        continue
                    text = clean_vn_text(text)
                    if len(text) < MIN_TEXT:
                        stats.skipped_short += 1
                        continue
                    if not _is_vietnamese(text):
                        stats.skipped_lang += 1
                        continue
                    text = text[:MAX_TEXT]

                    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
                    if await ckpt.is_text_seen(text_hash):
                        stats.dup_text += 1
                        continue

                    record = {
                        "url": url,
                        "title": clean_vn_text(item["title"])[:300],
                        "source": item["source"],
                        "published_ts": item["published_ts"],
                        "crawled_at": datetime.now(timezone.utc).isoformat(),
                        "text": text,
                    }
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                    stats.bytes_written += len(text.encode("utf-8"))
                    stats.written += 1
                    await ckpt.mark(url)
                    await ckpt.mark_text(text_hash)
                else:
                    stats.skipped_short += 1

                now = time.time()
                if now - last_stats >= STATS_INTERVAL:
                    log.info("Worker %d: %s", worker_id, stats.summary())
                    last_stats = now

    log.info("Worker %d done: %s", worker_id, stats.summary())


async def discover_loop(
    feeds: list[tuple[str, str]],
    queue: asyncio.Queue,
    ckpt: Checkpoint,
    stats: Stats,
    stop: asyncio.Event,
    once: bool,
    sitemap: bool = True,
    max_sub: int = 60,
) -> None:
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(20.0),
        headers={"User-Agent": UA},
    ) as client:
        while not stop.is_set():
            added = 0
            if sitemap:
                added += await sitemap_discover(client, queue, ckpt, stats, stop, max_sub)
            for name, url in feeds:
                if stop.is_set():
                    break
                for item in await fetch_feed(client, name, url):
                    if await ckpt.is_seen(item["url"]):
                        continue
                    await ckpt.mark(item["url"])
                    await queue.put(item)
                    added += 1
            stats.found += added
            log.info("Discovery pass: %d new URLs (total found=%d)", added, stats.found)
            if once:
                break
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_INTERVAL)
            except asyncio.TimeoutError:
                pass


async def stats_reporter(stats: Stats, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=STATS_INTERVAL)
        except asyncio.TimeoutError:
            pass
        if stats.written:
            log.info("STATUS %s", stats.summary())


async def main(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt = Checkpoint(out_dir / "checkpoint.db")

    feeds = list(RSS_FEEDS)
    if args.feeds_file:
        extra = []
        for line in Path(args.feeds_file).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                parts = line.split(None, 1)
                extra.append((parts[0], parts[1]) if len(parts) == 2 else ("custom", parts[0]))
        feeds.extend(extra)

    log.info("Crawler start: %d feeds, workers=%d, delay=%.1fs, out=%s", len(feeds), args.workers, args.delay, out_dir)

    queue: asyncio.Queue = asyncio.Queue(maxsize=args.queue_size)
    stop = asyncio.Event()
    stats = Stats()

    loop = asyncio.get_running_loop()
    for sig in ("SIGINT", "SIGTERM"):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    tasks = [asyncio.create_task(discover_loop(feeds, queue, ckpt, stats, stop, args.once, sitemap=not args.no_sitemap, max_sub=args.sitemap_subs))]
    tasks += [
        asyncio.create_task(crawl_worker(i, queue, out_dir, args.delay, ckpt, stats, stop))
        for i in range(args.workers)
    ]
    tasks.append(asyncio.create_task(stats_reporter(stats, stop)))

    try:
        while not stop.is_set():
            if args.max_articles and stats.written >= args.max_articles:
                log.info("Reached --max-articles=%d", args.max_articles)
                break
            if args.max_mb and stats.bytes_written >= args.max_mb * 1024 * 1024:
                log.info("Reached --max-mb=%.0f", args.max_mb)
                break
            await asyncio.sleep(2)
    finally:
        stop.set()
        for _ in range(args.workers):
            await queue.put(None)
        await asyncio.gather(*tasks, return_exceptions=True)
        ckpt.close()

    mb = stats.bytes_written / (1024 * 1024)
    log.info("DONE %s", stats.summary())
    log.info("Output: %s (%.1f MB)", out_dir, mb)
    return 0 if stats.written else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out-dir", default="data/vn_corpus", help="output directory (default: data/vn_corpus)")
    p.add_argument("--workers", type=int, default=4, help="concurrent workers (default: 4)")
    p.add_argument("--delay", type=float, default=0.4, help="min seconds between requests per domain (default: 0.4)")
    p.add_argument("--queue-size", type=int, default=5000, help="URL queue capacity (default: 5000)")
    p.add_argument("--feeds-file", default=None, help="optional file with extra RSS feeds (name URL per line)")
    p.add_argument("--no-sitemap", action="store_true", help="disable sitemap archive discovery")
    p.add_argument("--sitemap-subs", type=int, default=60, help="max child sitemaps per site per pass (default: 60)")
    p.add_argument("--max-articles", type=int, default=None, help="stop after N articles written")
    p.add_argument(
        "--max-mb",
        type=float,
        default=10000,
        help="stop after N MB of cleaned text written (default: 10000 = 10GB)",
    )
    p.add_argument("--once", action="store_true", help="single discovery pass, then stop when queue drains")
    p.add_argument("--log-level", default="INFO", help="logging level (default: INFO)")
    return p.parse_args(argv)


if __name__ == "__main__":
    sys.exit(asyncio.run(main(parse_args())))
