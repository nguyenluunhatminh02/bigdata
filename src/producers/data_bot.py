"""
Sentiment Data Bot - Multi-source data collector for sentiment analysis.
Cào dữ liệu từ RSS feeds, HackerNews, NewsAPI với nhiều trending keywords.

Usage:
    set KAFKA_SERVERS=localhost:9092
    python src/producers/data_bot.py
"""

import hashlib
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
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
    make_producer,
    send_to_kafka,
    shutdown_requested,
    install_shutdown_hook,
    flush_all,
)


# =============================================================================
# API key validation helper
# =============================================================================
def _validate_api_key(name: str, value: str) -> bool:
    """Validate that an API key is non-empty and of reasonable length.

    Returns True if the key passes validation, False otherwise.
    Logs a warning on failure.
    """
    if not value or not value.strip():
        logger.warning("[DataBot] %s is empty or missing — collector will be skipped", name)
        return False
    if len(value.strip()) < 8:
        logger.warning("[DataBot] %s looks too short (len=%d) — likely invalid", name, len(value.strip()))
        return False
    if value.strip() == "your_youtube_api_key_here" or value.strip() == "your_newsapi_key_here":
        logger.warning("[DataBot] %s still has placeholder value — collector will be skipped", name)
        return False
    return True

logger = get_logger("data_bot")

KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")

TRENDING_KEYWORDS = [
    "ChatGPT", "Apple", "iPhone", "Tesla", "AI",
    "Google", "Microsoft", "Bitcoin", "NVIDIA", "Meta",
    "Trump", "Biden", "Ukraine", "Climate", "SpaceX",
]

RSS_FEEDS = [
    ("bbc", "https://feeds.bbci.co.uk/news/rss.xml"),
    ("cnn", "https://rss.cnn.com/rss/edition.rss"),
    ("techcrunch", "https://techcrunch.com/feed/"),
    ("theverge", "https://www.theverge.com/rss/index.xml"),
    ("reuters", "https://www.reutersagency.com/feed/"),
    ("npr", "https://feeds.npr.org/1001/rss.xml"),
    ("abcnews", "https://abcnews.go.com/abcnews/topstories"),
    ("washington", "https://feeds.washingtonpost.com/rss/world"),
    ("economist", "https://www.economist.com/feeds/print-sections/77/business.xml"),
    ("wired", "https://www.wired.com/feed/rss"),
    ("hackernews", "https://hnrss.org/frontpage"),
    ("ars", "https://feeds.arstechnica.com/arstechnica/index"),
    ("vnexpress", "https://vnexpress.net/rss/tin-moi-nhat.rss"),
    ("tuoitre", "https://tuoitre.vn/rss/tin-moi-nhat.rss"),
    ("thanhnien", "https://thanhnien.vn/rss/home.rss"),
    ("dantri", "https://dantri.com.vn/rss/trangchu.rss"),
    ("vietnamnet", "https://vietnamnet.vn/rss/home.rss"),
    ("nguoiduatin", "https://www.nguoiduatin.vn/rss/trang-chu.rss"),
    ("tienphong", "https://tienphong.vn/rss/home.rss"),
    ("zingnews", "https://zingnews.vn/rss/home.rss"),
    ("cafebiz", "https://cafebiz.vn/rss/trang-chu.rss"),
    ("cafef", "https://cafef.vn/rss/trang-chu.rss"),
    ("kenh14", "https://kenh14.vn/rss/home.rss"),
    ("ngoisao", "https://ngoisao.vn/rss/home.rss"),
    ("saostar", "https://www.saostar.vn/rss/trang-chu.rss"),
    ("genk", "https://genk.vn/rss/home.rss"),
]

# Shared state guarded by a lock
_seen_lock = threading.Lock()
_seen: set[str] = set()
_stats = StatsTracker()
_producer = None


def _send(producer, data: dict) -> bool:
    ok = send_to_kafka(producer, KAFKA_TOPIC, data, logger)
    if ok:
        _stats.ok()
    else:
        _stats.fail()
    return ok


# ═══════════════════════════════════════════════
#  RSS Collector
# ═══════════════════════════════════════════════
def collect_rss():
    global _seen, _stats
    logger.info("[RSS] Starting with %d feeds", len(RSS_FEEDS))
    while not shutdown_requested():
        for name, url in RSS_FEEDS:
            try:
                req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urlopen(req, timeout=15) as r:
                    root = ElementTree.fromstring(r.read())
                count = 0
                for item in root.iter("item"):
                    title = item.findtext("title", "")
                    desc = item.findtext("description", "")
                    link = item.findtext("link", "")
                    pub = item.findtext("pubDate", "")
                    if not title and not desc:
                        continue
                    body = (title + ". " + desc).replace("<![CDATA[", "").replace("]]>", "").strip()
                    if len(body) < 20:
                        continue
                    item_id = "rss_" + hashlib.md5((link or title).encode()).hexdigest()[:16]
                    with _seen_lock:
                        if item_id in _seen:
                            continue
                        _seen.add(item_id)
                    ts = time.time()
                    if pub:
                        try:
                            ts = parsedate_to_datetime(pub).timestamp()
                        except Exception:
                            pass
                    data = {
                        "comment_id": item_id,
                        "author": item.findtext("{http://purl.org/dc/elements/1.1/}creator") or "unknown",
                        "body": body[:2000],
                        "created_utc": ts,
                        "subreddit": f"rss_{name}",
                    }
                    _send(_producer, data)
                    count += 1
                logger.info("[RSS] %s: %d articles", name, count)
            except Exception as exc:
                logger.error("[RSS] %s error: %s", name, exc)
        logger.info("[RSS] Stats: sent=%d errors=%d", _stats.sent, _stats.errors)
        time.sleep(180)


# ═══════════════════════════════════════════════
#  HackerNews Collector
# ═══════════════════════════════════════════════
def collect_hackernews():
    global _seen, _stats
    logger.info("[HN] Starting HackerNews collector")
    hn_base = "https://hacker-news.firebaseio.com/v0"
    ua = {"User-Agent": "BigDataSentiment/1.0"}
    while not shutdown_requested():
        try:
            ids = json.loads(urlopen(Request(f"{hn_base}/topstories.json", headers=ua), timeout=15).read())
            for sid in ids[:20]:
                with _seen_lock:
                    if sid in _seen:
                        continue
                    _seen.add(sid)
                story = json.loads(urlopen(Request(f"{hn_base}/item/{sid}.json", headers=ua), timeout=10).read())
                if not story or story.get("type") != "story":
                    continue
                title = story.get("title", "")
                by = story.get("by", "anonymous")
                ts = float(story.get("time", time.time()))
                story_id = f"hn_story_{sid}"
                with _seen_lock:
                    if story_id not in _seen:
                        _seen.add(story_id)
                        data = {
                            "comment_id": story_id,
                            "author": by,
                            "body": title[:2000],
                            "created_utc": ts,
                            "subreddit": "hackernews",
                        }
                        _send(_producer, data)

                if story.get("kids"):
                    for kid_id in story["kids"][:10]:
                        try:
                            kid = json.loads(urlopen(
                                Request(f"{hn_base}/item/{kid_id}.json", headers=ua), timeout=10
                            ).read())
                            if not kid or kid.get("type") != "comment":
                                continue
                            cid = f"hn_{kid_id}"
                            with _seen_lock:
                                if cid in _seen:
                                    continue
                                _seen.add(cid)
                            text = (kid.get("text") or "")[:2000]
                            if len(text) < 5:
                                continue
                            data = {
                                "comment_id": cid,
                                "author": kid.get("by", "anonymous"),
                                "body": text,
                                "created_utc": float(kid.get("time", ts)),
                                "subreddit": "hackernews",
                            }
                            _send(_producer, data)
                        except Exception:
                            pass
            logger.info("[HN] Stats: sent=%d", _stats.sent)
        except Exception as exc:
            logger.error("[HN] Error: %s", exc)
        time.sleep(120)


# ═══════════════════════════════════════════════
#  NewsAPI Collector
# ═══════════════════════════════════════════════
def collect_newsapi():
    global _seen, _stats
    api_key = os.getenv("NEWSAPI_KEY", "")
    if not _validate_api_key("NEWSAPI_KEY", api_key):
        logger.info("[NewsAPI] Skipped — no valid API key")
        return
    logger.info("[NewsAPI] Starting with %d keywords", len(TRENDING_KEYWORDS))
    kw_index = 0
    while not shutdown_requested():
        keyword = TRENDING_KEYWORDS[kw_index % len(TRENDING_KEYWORDS)]
        kw_index += 1
        try:
            url = f"https://newsapi.org/v2/everything?q={keyword}&pageSize=20&sortBy=publishedAt&apiKey={api_key}"
            req = Request(url, headers={"User-Agent": "BigDataSentiment/1.0"})
            resp = json.loads(urlopen(req, timeout=15).read())
            if resp.get("status") != "ok":
                logger.warning("[NewsAPI] %s: %s", keyword, resp.get("message", ""))
                time.sleep(30)
                continue
            for art in resp.get("articles", []):
                title = art.get("title", "") or ""
                desc = art.get("description", "") or ""
                art_url = art.get("url", "")
                source = art.get("source", {}).get("name", "unknown")
                body = (title + ". " + desc).strip()
                if len(body) < 20:
                    continue
                art_id = "news_" + hashlib.md5(art_url.encode()).hexdigest()[:16]
                with _seen_lock:
                    if art_id in _seen:
                        continue
                    _seen.add(art_id)
                ts = time.time()
                try:
                    ts = datetime.fromisoformat((art.get("publishedAt") or "").replace("Z", "+00:00")).timestamp()
                except Exception:
                    pass
                data = {
                    "comment_id": art_id,
                    "author": source,
                    "body": body[:2000],
                    "created_utc": ts,
                    "subreddit": f"news_{keyword.lower().replace(' ','_')}",
                }
                _send(_producer, data)
            logger.info("[NewsAPI] %s done", keyword)
        except Exception as exc:
            logger.error("[NewsAPI] Error: %s", exc)
        time.sleep(30)


# ═══════════════════════════════════════════════
#  YouTube Collector
# ═══════════════════════════════════════════════
def collect_youtube():
    global _seen, _stats
    api_key = os.getenv("YOUTUBE_API_KEY", "")
    if not _validate_api_key("YOUTUBE_API_KEY", api_key):
        logger.info("[YouTube] Skipped — no valid API key")
        return
    logger.info("[YouTube] Starting with %d keywords", len(TRENDING_KEYWORDS))
    kw_index = 0
    while not shutdown_requested():
        keyword = TRENDING_KEYWORDS[kw_index % len(TRENDING_KEYWORDS)]
        kw_index += 1
        try:
            search_url = (
                f"https://www.googleapis.com/youtube/v3/search?"
                f"part=snippet&q={keyword}&type=video&maxResults=3"
                f"&order=relevance&key={api_key}"
            )
            videos = json.loads(urlopen(Request(search_url), timeout=10).read())
            for item in videos.get("items", []):
                vid = item["id"]["videoId"]
                comments_url = (
                    f"https://www.googleapis.com/youtube/v3/commentThreads?"
                    f"part=snippet&videoId={vid}&maxResults=10&key={api_key}"
                )
                try:
                    comments = json.loads(urlopen(Request(comments_url), timeout=10).read())
                    for cm in comments.get("items", []):
                        snippet = cm["snippet"]["topLevelComment"]["snippet"]
                        cmid = f"yt_{vid}_{cm['id']}"
                        with _seen_lock:
                            if cmid in _seen:
                                continue
                            _seen.add(cmid)
                        data = {
                            "comment_id": cmid,
                            "author": snippet.get("authorDisplayName", "unknown"),
                            "body": (snippet.get("textDisplay", "") or "")[:2000],
                            "created_utc": datetime.fromisoformat(
                                snippet["publishedAt"].replace("Z", "+00:00")
                            ).timestamp(),
                            "subreddit": f"youtube_{keyword.lower().replace(' ','_')}",
                        }
                        _send(_producer, data)
                except Exception:
                    pass
            logger.info("[YouTube] %s done", keyword)
        except Exception as exc:
            logger.error("[YouTube] Error: %s", exc)
        time.sleep(15)


# ═══════════════════════════════════════════════
#  Main
# ═══════════════════════════════════════════════
def main():
    global _producer
    install_shutdown_hook()
    logger.info("=" * 50)
    logger.info("SENTIMENT DATA BOT")
    logger.info("  Kafka: %s / %s", KAFKA_BOOTSTRAP, KAFKA_TOPIC)
    logger.info("  RSS feeds: %d", len(RSS_FEEDS))
    logger.info("  Keywords: %s", ", ".join(TRENDING_KEYWORDS))
    logger.info("=" * 50)

    _producer = make_producer(KAFKA_BOOTSTRAP)

    threads = [
        threading.Thread(target=collect_rss, daemon=True),
        threading.Thread(target=collect_hackernews, daemon=True),
    ]

    if _validate_api_key("NEWSAPI_KEY", os.getenv("NEWSAPI_KEY", "")):
        threads.append(threading.Thread(target=collect_newsapi, daemon=True))
    if _validate_api_key("YOUTUBE_API_KEY", os.getenv("YOUTUBE_API_KEY", "")):
        threads.append(threading.Thread(target=collect_youtube, daemon=True))

    for t in threads:
        t.start()
        time.sleep(1)

    try:
        while not shutdown_requested():
            time.sleep(60)
            _stats.log_summary(logger)
    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        flush_all()
        _stats.log_summary(logger)


if __name__ == "__main__":
    main()
