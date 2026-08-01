"""
YouTube Comments Producer — streams comments from YouTube videos matching a keyword.

Environment:
  YOUTUBE_API_KEY    — Google API key with YouTube Data API v3 enabled
  SEARCH_KEYWORD     — keyword to search for (default: "trending")
  KAFKA_SERVERS      — default: localhost:9092
  KAFKA_TOPIC        — default: social-media-topic
  POLL_INTERVAL      — seconds between polls (default: 30)
  MAX_RESULTS        — videos to fetch per poll (default: 5)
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

logger = get_logger("youtube_producer")

creds = require_env("YOUTUBE_API_KEY")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")
SEARCH_KEYWORD = os.getenv("SEARCH_KEYWORD", "trending")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "30"))
MAX_RESULTS = int(os.getenv("MAX_RESULTS", "5"))


def _json_get(url: str) -> dict:
    req = Request(url, headers={"User-Agent": "BigDataSentiment/1.0"})
    with urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def _find_videos(keyword: str, max_results: int) -> list[dict]:
    url = (
        f"https://www.googleapis.com/youtube/v3/search?"
        f"part=snippet&q={quote(keyword)}&type=video&maxResults={max_results}"
        f"&order=date&key={creds['YOUTUBE_API_KEY']}"
    )
    return _json_get(url).get("items", [])


def _get_comments(video_id: str, max_comments: int = 20) -> list[dict]:
    url = (
        f"https://www.googleapis.com/youtube/v3/commentThreads?"
        f"part=snippet&videoId={video_id}&maxResults={max_comments}"
        f"&key={creds['YOUTUBE_API_KEY']}"
    )
    results = []
    for item in _json_get(url).get("items", []):
        snippet = item["snippet"]["topLevelComment"]["snippet"]
        results.append({
            "comment_id": f"yt_{video_id}_{item['id']}",
            "author": snippet.get("authorDisplayName", "unknown"),
            "body": snippet.get("textDisplay", ""),
            "created_utc": datetime.fromisoformat(
                snippet["publishedAt"].replace("Z", "+00:00")
            ).timestamp(),
            "subreddit": f"youtube_{video_id}",
        })
    return results


def run():
    install_shutdown_hook()
    logger.info("YouTube Producer starting (keyword=%s, interval=%ds)", SEARCH_KEYWORD, POLL_INTERVAL)

    producer = make_producer(KAFKA_BOOTSTRAP)
    seen: set[str] = set()
    stats = StatsTracker()

    try:
        while not shutdown_requested():
            videos = _find_videos(SEARCH_KEYWORD, MAX_RESULTS)
            for vid in videos:
                vid_id = vid["id"]["videoId"]
                if vid_id in seen:
                    continue
                seen.add(vid_id)
                title = vid["snippet"]["title"]
                logger.info("Video: %s (%s)", title[:60], vid_id)

                comments = _get_comments(vid_id)
                for c in comments:
                    if c["comment_id"] in seen:
                        continue
                    seen.add(c["comment_id"])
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
