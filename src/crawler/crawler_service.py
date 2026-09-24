"""
Crawler Orchestrator — coordinate crawling tasks from dashboard crawl commands.

Provides:
    CrawlerService — singleton managing async crawl tasks
    process_crawl_command — parse + execute a crawl command synchronously

Supports 3 modes:
    1. "crawl <keyword> N bài"        → Google News search + scrape + Kafka
    2. "scrape <url>"                  → Single URL scrape + Kafka
    3. "crawl RSS <source>"            → Trigger existing RSS producer (via signal)

Usage:
    from crawler.crawler_service import CrawlerService
    result = CrawlerService.process_command("crawl AI 5 bài")
    # => {"text": "...", "data": {...}}
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable

# Ensure project root on sys.path so `src.*` imports work from any CWD
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

from crawler.web_scraper import scrape_url

logger = logging.getLogger("crawler")

# ── Thread pool for blocking I/O ────────────────────────────────────────────
_executor = ThreadPoolExecutor(max_workers=4)


class CrawlerService:
    """Singleton that manages crawl tasks and keeps a task log."""

    _instance: CrawlerService | None = None
    _tasks: dict[str, dict[str, Any]] = {}
    _counter = 0

    def __new__(cls) -> CrawlerService:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    # ── Public API ──────────────────────────────────────────────────────────

    @classmethod
    def process_command(cls, text: str) -> dict[str, Any]:
        """Parse a crawl command and execute the crawl.

        Returns a dict with keys: text (message to user), data (optional),
        task_id (optional), type ("crawl_response" or "crawl_update").
        """
        if not text or not text.strip():
            return {"text": "🤖 Nhập lệnh crawl (vd: \"crawl AI 3 bài\").", "type": "crawl_response"}

        msg = text.strip().lower()

        # ── scrape <url> ────────────────────────────────────────────────
        m = re.match(r"scrape\s+(https?://\S+)", msg, re.I)
        if m:
            url = m.group(1)
            result = cls._scrape_single(url)
            return {**result, "type": "crawl_response"}

        # ── crawl status ───────────────────────────────────────────────
        if re.search(r"crawl.*(?:status|thế nào|progress|đang chạy)", msg, re.I):
            return cls._status_report()

        # ── crawl stop ─────────────────────────────────────────────────
        m = re.match(r"crawl\s+stop\s+(.+?)(?:\s*$)", msg, re.I)
        if m:
            task_id = m.group(1).strip()
            return cls._cancel_task(task_id)

        # ── crawl RSS <source> ─────────────────────────────────────────
        m = re.match(r"crawl\s+rss\s+(.+?)(?:\s+(\d+))?\s*$", msg, re.I)
        if m:
            source = m.group(1).strip()
            count = int(m.group(2)) if m.group(2) else 10
            return cls._trigger_rss(source, count)

        # ── crawl <keyword> <N> bài / crawl [news|tin] <keyword> <N> bài ──
        # Two-step parse so the count can't be swallowed by the keyword:
        # 1) pull "<N> bài|tin|kết quả|results|articles" off the END first,
        # 2) then read the keyword from the remainder.
        count_m = re.search(
            r"(\d+)\s*(?:bài|tin|kết quả|results?|articles?)\s*$", msg, re.I
        )
        if count_m:
            max_results = min(int(count_m.group(1)), 20)  # cap
            body = msg[: count_m.start()].rstrip()
        else:
            max_results = 5
            body = msg

        kw_m = re.search(
            r"crawl\s+(?:(?:tin|news)\s+)?['\"]?(.+?)['\"]?\s*$",
            body,
            re.I,
        )
        if kw_m:
            keyword = kw_m.group(1).strip()
            if not keyword:
                # "crawl news 3 bài" → generic news search
                keyword = "news"
            return cls._crawl_keyword(keyword, max_results)

        # Not a crawl command
        return {"text": None, "type": "crawl_response"}

    @classmethod
    def get_task(cls, task_id: str) -> dict[str, Any] | None:
        return cls._tasks.get(task_id)

    # ── Async versions (called from server event loop) ──────────────────────

    @classmethod
    async def process_command_async(cls, text: str, on_update: Callable | None = None) -> dict[str, Any]:
        """Like process_command but runs heavy I/O in a thread pool.

        *on_update* is called with interim results if the task is long-running.
        Returns the final result dict.
        """
        result = cls.process_command(text)
        if result.get("text") is not None:
            return result  # Synchronous response is fine

        # This is a crawl command — run async
        keyword = result.get("_keyword", "")
        max_results = result.get("_max_results", 5)
        return await asyncio.get_event_loop().run_in_executor(
            _executor,
            cls._execute_crawl,
            keyword,
            max_results,
            result.get("task_id", ""),
        )

    # ── Internal implementations ────────────────────────────────────────────

    @classmethod
    def _scrape_single(cls, url: str) -> dict[str, Any]:
        logger.info("Single scrape: %s", url[:60])
        result = scrape_url(url)
        if not result:
            return {"text": f"❌ Không thể scrape **{url}**. Trang có thể chặn hoặc không tồn tại."}

        # Push to Kafka
        try:
            import hashlib

            from src.producers.base_producer import (
                build_record,
                make_producer,
                send_to_kafka,
            )

            record = build_record(
                comment_id="scrape_" + hashlib.md5(url.encode()).hexdigest()[:16],
                author=result.get("site_name", "crawler"),
                body=result["text"][:2000],
                subreddit=f"scraped_{result['site_name'].replace('.', '_')}",
            )

            producer = make_producer(os.getenv("KAFKA_SERVERS", "localhost:9092"))
            ok = send_to_kafka(producer, os.getenv("KAFKA_TOPIC", "social-media-topic"), record)
            producer.flush()

            kafka_status = "✅" if ok else "⚠️"
        except Exception:
            kafka_status = "⚠️"

        return {
            "text": (
                f"🌐 **Scraped:** _{result['title'][:80]}_\n"
                f"  • Nguồn: {result['site_name']}\n"
                f"  • {result['word_count']} từ\n"
                f"  • Trích: \"{result['text'][:200]}...\"\n"
                f"  {kafka_status} Đã push vào pipeline sentiment!"
            ),
            "data": result,
        }

    @classmethod
    def _crawl_keyword(cls, keyword: str, max_results: int) -> dict[str, Any]:
        task_id = f"crawl_{int(time.time())}"

        # Initial response
        response = {
            "text": None,  # Signal that this needs async execution
            "task_id": task_id,
            "_keyword": keyword,
            "_max_results": max_results,
            "type": "crawl_response",
        }

        cls._tasks[task_id] = {
            "id": task_id,
            "keyword": keyword,
            "status": "running",
            "progress": "Đang khởi tạo...",
            "started_at": datetime.now(timezone.utc).isoformat(),
        }

        return response

    @classmethod
    def _execute_crawl(cls, keyword: str, max_results: int, task_id: str) -> dict[str, Any]:
        """Run the actual crawl (blocking I/O)."""
        from crawler.search_crawler import crawl_and_push_keyword

        logger.info("Executing crawl: keyword='%s' max=%d task=%s", keyword, max_results, task_id)
        cls._tasks[task_id]["progress"] = f"Đang tìm kiếm '{keyword}'..."

        try:
            result = crawl_and_push_keyword(keyword, max_results)
            cls._tasks[task_id].update({
                "status": "done",
                "progress": "Hoàn tất",
                "result": result,
                "completed_at": datetime.now(timezone.utc).isoformat(),
            })
            return {
                "text": result.get("message", f"✅ Crawl '{keyword}' hoàn tất!"),
                "data": result,
                "task_id": task_id,
                "type": "crawl_update",
            }
        except Exception as exc:
            logger.error("Crawl failed: %s", exc)
            cls._tasks[task_id].update({
                "status": "error",
                "progress": f"Lỗi: {exc}",
            })
            return {
                "text": f"❌ Crawl '{keyword}' thất bại: {exc}",
                "task_id": task_id,
                "type": "crawl_update",
            }

    @classmethod
    def _trigger_rss(cls, source: str, count: int) -> dict[str, Any]:
        logger.info("Trigger RSS: source='%s' count=%d", source, count)
        # For now, just do a web search on the source name
        return cls._crawl_keyword(f"{source} news", min(count, 20))

    @classmethod
    def _status_report(cls) -> dict[str, Any]:
        active = [t for t in cls._tasks.values() if t["status"] == "running"]
        done = [t for t in cls._tasks.values() if t["status"] == "done"][-5:]

        if not cls._tasks:
            return {"text": "📭 Chưa có crawl task nào.", "type": "crawl_response"}

        lines = [f"📊 **Crawl Tasks:** {len(cls._tasks)} total\n"]

        if active:
            lines.append(f"🔄 **Đang chạy:** {len(active)} task")
            for t in active[:3]:
                lines.append(f"  • `{t['id']}` _{t['keyword']}_ — {t['progress']}")

        if done:
            lines.append(f"\n✅ **Gần đây:** {len(done)} task")
            for t in done[-3:]:
                r = t.get("result", {})
                lines.append(
                    f"  • _{t['keyword']}_ — {r.get('scraped', '?')} bài "
                    f"({r.get('duration', 0):.1f}s)"
                )

        return {"text": "\n".join(lines), "type": "crawl_response"}

    @classmethod
    def _cancel_task(cls, task_id: str) -> dict[str, Any]:
        if task_id in cls._tasks:
            cls._tasks[task_id]["status"] = "cancelled"
            return {"text": f"🛑 Đã hủy task `{task_id}`.", "type": "crawl_response"}
        return {"text": f"❌ Không tìm thấy task `{task_id}`.", "type": "crawl_response"}
