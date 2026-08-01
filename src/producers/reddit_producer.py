"""
Reddit Real-Time Comment Producer

Connects to a subreddit via PRAW streaming API and pushes each new comment
into a Kafka topic for downstream Spark processing.

Rate-limit handling:
  - ratelimit_seconds=300 makes PRAW sleep automatically on HTTP 429.
  - PRAW's requests.Session is NOT thread-safe → this runs single-threaded.

Usage:
    set REDDIT_CLIENT_ID=xxx & set REDDIT_CLIENT_SECRET=xxx
    python src/producers/reddit_producer.py
"""

import os
import sys
import time

import praw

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

logger = get_logger("reddit_producer", log_file="reddit_producer.log")

# =============================================================================
# CONFIGURATION
# =============================================================================
creds = require_env("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")
REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT", "BigDataSentiment/1.0")
SUBREDDIT_NAME = os.getenv("SUBREDDIT_NAME", "technology")
SEARCH_KEYWORD = os.getenv("SEARCH_KEYWORD", "").lower().strip()

# =============================================================================
# REDDIT CLIENT
# =============================================================================
try:
    reddit = praw.Reddit(
        client_id=creds["REDDIT_CLIENT_ID"],
        client_secret=creds["REDDIT_CLIENT_SECRET"],
        user_agent=REDDIT_USER_AGENT,
        ratelimit_seconds=300,
        timeout=30,
    )
    _ = reddit.subreddit("python").fullname  # connectivity check
    logger.info("Reddit client ready (ua=%s)", REDDIT_USER_AGENT)
except Exception as exc:
    logger.error("Reddit init failed: %s", exc)
    raise SystemExit(1) from exc

# =============================================================================
# KAFKA PRODUCER
# =============================================================================
producer = make_producer(KAFKA_BOOTSTRAP)
logger.info("Kafka producer ready → %s", KAFKA_BOOTSTRAP)

# =============================================================================
# MAIN LOOP
# =============================================================================
def stream_comments() -> None:
    install_shutdown_hook()
    stats = StatsTracker()

    if SEARCH_KEYWORD:
        logger.info("Streaming from r/%s filtering keyword='%s' …", SUBREDDIT_NAME, SEARCH_KEYWORD)
    else:
        logger.info("Streaming from r/%s …", SUBREDDIT_NAME)

    try:
        subreddit = reddit.subreddit(SUBREDDIT_NAME)

        for comment in subreddit.stream.comments(skip_existing=True, pause_after=0):
            if shutdown_requested():
                break
            if comment is None:
                time.sleep(0.1)
                continue

            if SEARCH_KEYWORD and SEARCH_KEYWORD not in comment.body.lower():
                continue

            try:
                cid = comment.id
                body = comment.body
                if not cid or not body or len(body.strip()) < 2:
                    stats.fail()
                    continue

                data = {
                    "comment_id": cid,
                    "author": str(comment.author) if comment.author else "[deleted]",
                    "body": body,
                    "created_utc": float(comment.created_utc),
                    "subreddit": comment.subreddit.display_name,
                }

                if send_to_kafka(producer, KAFKA_TOPIC, data, logger):
                    stats.ok()
                    logger.info("[%d] %s: %s", stats.sent, data["author"], body[:80].replace("\n", " "))
                else:
                    stats.fail()

                stats.log_every(logger)

            except KeyboardInterrupt:
                raise
            except Exception as exc:
                logger.error("Comment error: %s", exc)
                stats.fail()

    except KeyboardInterrupt:
        logger.info("Interrupted")
    except Exception as exc:
        logger.error("Stream error: %s", exc)
    finally:
        flush_all()
        stats.log_summary(logger)


if __name__ == "__main__":
    stream_comments()
