"""
HackerNews Producer — streams top stories and comments from HackerNews API.
No API key required. Free. Real-time.

Environment:
  SEARCH_KEYWORD     — keyword to filter stories (optional, empty = all)
  KAFKA_SERVERS      — default: localhost:9092
  KAFKA_TOPIC        — default: social-media-topic
  POLL_INTERVAL      — seconds between polls (default: 60)
  MAX_STORIES        — top stories to fetch per poll (default: 10)
"""

import json
import os
import sys
import time
from urllib.request import Request, urlopen

# Ensure project root on sys.path so `src.*` imports work from any CWD
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from src.producers.base_producer import (
    StatsTracker,
    flush_all,
    get_logger,
    install_shutdown_hook,
    make_producer,
    send_to_kafka,
    shutdown_requested,
)

logger = get_logger("hackernews_producer")

SEARCH_KEYWORD = os.getenv("SEARCH_KEYWORD", "").lower().strip()
KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "60"))
MAX_STORIES = int(os.getenv("MAX_STORIES", "10"))

HN_BASE = "https://hacker-news.firebaseio.com/v0"
UA = {"User-Agent": "BigDataSentiment/1.0"}


def _json_get(url: str) -> dict | list:
    with urlopen(Request(url, headers=UA), timeout=15) as r:
        return json.loads(r.read())


def _fetch_comments(kids: list[int], max_depth: int = 2, thread_url: str = "") -> list[dict]:
    """Fetch comments recursively; each carries the parent thread's URL.

    thread_url is the HN thread link (news.ycombinator.com/item?id={story}) so
    comments have a source they belong to even though the comment payload
    itself has no article URL.
    """
    results = []
    for kid_id in kids[:20]:
        item = _json_get(f"{HN_BASE}/item/{kid_id}.json")
        if not item or item.get("type") != "comment":
            continue
        text = (item.get("text") or "")[:2000]
        if len(text) < 5:
            continue
        results.append({
            "comment_id": f"hn_{kid_id}",
            "author": item.get("by", "anonymous"),
            "body": text,
            "created_utc": float(item.get("time", time.time())),
            "subreddit": "hackernews",
            "url": thread_url,
        })
        if item.get("kids") and max_depth > 1:
            results.extend(_fetch_comments(item["kids"], max_depth - 1, thread_url))
    return results


def _matches_keyword(item: dict) -> bool:
    if not SEARCH_KEYWORD:
        return True
    title = (item.get("title") or "").lower()
    text = (item.get("text") or "").lower()
    return SEARCH_KEYWORD in title or SEARCH_KEYWORD in text


def run():
    install_shutdown_hook()
    logger.info("HackerNews Producer starting (keyword=%s, interval=%ds)", SEARCH_KEYWORD or "all", POLL_INTERVAL)

    producer = make_producer(KAFKA_BOOTSTRAP)
    seen: set[int | str] = set()
    stats = StatsTracker()

    try:
        while not shutdown_requested():
            top_ids = _json_get(f"{HN_BASE}/topstories.json")
            logger.info("Fetched %d top stories", len(top_ids))

            for sid in top_ids[:MAX_STORIES]:
                if sid in seen:
                    continue
                seen.add(sid)

                story = _json_get(f"{HN_BASE}/item/{sid}.json")
                if not story or story.get("type") != "story":
                    continue

                if not _matches_keyword(story):
                    continue

                title = story.get("title", "") or ""
                by = story.get("by", "anonymous")
                ts = float(story.get("time", time.time()))
                # Source URL: article link for external stories; the HN thread
                # itself (news.ycombinator.com/item?id=) otherwise. Comments in
                # the thread share this URL as their source.
                story_url = story.get("url") or f"https://news.ycombinator.com/item?id={sid}"
                thread_url = f"https://news.ycombinator.com/item?id={sid}"

                # Send story
                story_id = f"hn_story_{sid}"
                if story_id not in seen:
                    seen.add(story_id)
                    data = {
                        "comment_id": story_id,
                        "author": by,
                        "body": title[:2000],
                        "created_utc": ts,
                        "subreddit": "hackernews",
                        "url": story_url,
                    }
                    if send_to_kafka(producer, KAFKA_TOPIC, data, logger):
                        stats.ok()
                        logger.info("[%d] Story: %s", stats.sent, title[:60])
                    else:
                        stats.fail()

                # Comments
                if story.get("kids"):
                    for c in _fetch_comments(story["kids"], thread_url=thread_url):
                        if c["comment_id"] in seen:
                            continue
                        seen.add(c["comment_id"])
                        if SEARCH_KEYWORD and SEARCH_KEYWORD not in c["body"].lower():
                            continue
                        if send_to_kafka(producer, KAFKA_TOPIC, c, logger):
                            stats.ok()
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
