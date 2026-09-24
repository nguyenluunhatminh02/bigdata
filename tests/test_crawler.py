"""
Unit tests for src/crawler/ module.

Run:
    pytest tests/test_crawler.py -v
"""

from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest


class TestScrapeUrl:
    def test_invalid_url_returns_none(self):
        from crawler.web_scraper import scrape_url

        assert scrape_url("") is None
        assert scrape_url("not-a-url") is None
        assert scrape_url("ftp://invalid") is None

    def test_scrape_bbc_article(self):
        """Integration test: fetch a known public BBC article."""
        from crawler.web_scraper import scrape_url

        result = scrape_url("https://www.bbc.com/news/articles/cd11gnl2ee9o", timeout=15)
        if result is None:
            pytest.skip("BBC article unreachable (network/block)")

        assert result["url"].startswith("http")
        assert result["title"]
        assert result["text"]
        assert result["word_count"] > 10
        assert result["site_name"]

    def test_scrape_vnexpress(self):
        """Integration test: fetch VNExpress."""
        from crawler.web_scraper import scrape_url

        result = scrape_url(
            "https://vnexpress.net/ai-tao-ra-dot-bien-trong-cong-nghe-tai-chinh-4776886.html",
            timeout=15,
        )
        if result is None:
            pytest.skip("VNExpress unreachable (network/block)")

        assert result["title"]
        assert result["text"]
        assert result["word_count"] > 10

    def test_text_cleaned(self):
        """Scraped text should not contain raw HTML."""
        from crawler.web_scraper import scrape_url

        result = scrape_url("https://www.bbc.com/news/articles/cd11gnl2ee9o", timeout=15)
        if result is None:
            pytest.skip("BBC unreachable")
        assert "<script" not in (result["text"] or "")
        assert "{" not in (result["text"] or "")[:500]  # No JSON artifacts


class TestSearchNews:
    def test_empty_keyword_returns_empty(self):
        from crawler.search_crawler import search_news

        assert search_news("") == []
        assert search_news("   ") == []

    def test_search_returns_results(self):
        """Integration test: search Google News for a common keyword."""
        from crawler.search_crawler import search_news

        results = search_news("technology", max_results=3)
        if not results:
            pytest.skip("Google News RSS unreachable (network/block)")

        assert len(results) <= 3
        for r in results:
            assert r["url"].startswith("http")
            assert r["title"]
            assert r["source"]

    def test_result_has_required_fields(self):
        from crawler.search_crawler import search_news

        results = search_news("AI", max_results=1)
        if not results:
            pytest.skip("Google News unreachable")

        r = results[0]
        for field in ("url", "title", "source", "published", "snippet"):
            assert field in r, f"Missing field: {field}"


class TestCrawlService:
    def test_process_crawl_command(self):
        from crawler.crawler_service import CrawlerService

        result = CrawlerService.process_command("crawl AI 3 bài")
        assert result is not None
        assert "type" in result or "task_id" in result or "_keyword" in result

    def test_process_scrape_command(self):
        from crawler.crawler_service import CrawlerService

        result = CrawlerService.process_command("scrape https://example.com")
        assert result is not None
        # Should return a text response (either success or failure)
        assert result.get("text") is not None

    def test_process_status_command(self):
        from crawler.crawler_service import CrawlerService

        result = CrawlerService.process_command("crawl thế nào?")
        assert result is not None
        assert result.get("text") is not None

    def test_process_non_crawl_command(self):
        """Non-crawl commands should return text=None (pass-through)."""
        from crawler.crawler_service import CrawlerService

        result = CrawlerService.process_command("sentiment hôm nay thế nào?")
        assert result is not None
        assert result.get("text") is None  # Not a crawl command


class TestRssParser:
    def test_google_news_rss_parse(self):
        """Verify _parse_rss can handle real Google News RSS XML."""
        import httpx
        from crawler.search_crawler import _parse_rss

        try:
            with httpx.Client(follow_redirects=True, timeout=10) as client:
                resp = client.get(
                    "https://news.google.com/rss/search?q=AI&hl=en-US&gl=US",
                    headers={"User-Agent": "Mozilla/5.0 (compatible; BigDataCrawler/1.0)"},
                )
            xml = resp.text
        except Exception:
            pytest.skip("Google News RSS unreachable")

        items = _parse_rss(xml)
        assert len(items) > 0
        assert items[0]["url"].startswith("http")
        assert items[0]["title"]


class TestCrawlCommandGrammar:
    """Regression tests for the crawl-command parser grammar.

    The WS crawl bar sends text like "crawl news 3 bài"; the parser must
    produce keyword="news", max_results=3 (count pulled off the END first)
    instead of keyword="3 bài" with the 5-result fallback.
    """

    @pytest.fixture(autouse=True)
    def _isolate_tasks(self):
        """Keep the class-level _tasks dict isolated per test."""
        from crawler.crawler_service import CrawlerService

        saved = CrawlerService._tasks
        CrawlerService._tasks = {}
        yield
        CrawlerService._tasks = saved

    @pytest.mark.parametrize(
        "command, expected_keyword, expected_max",
        [
            ("crawl ai 3 bài", "ai", 3),
            ("crawl AI 2 bài", "ai", 2),
            ("crawl news 3 bài", "news", 3),
            ("crawl HN 5 bài", "hn", 5),
            ("crawl tin AI 3 bài", "ai", 3),
            ("crawl news AI 3 bài", "ai", 3),
            ('crawl "machine learning" 3 bài', "machine learning", 3),
            ("crawl machine learning tips", "machine learning tips", 5),
            ("crawl AI", "ai", 5),
            ("crawl ai 3 kết quả", "ai", 3),
            ("crawl ai 3 results", "ai", 3),
            ("crawl ai 2 tin", "ai", 2),
            ("crawl ai 25 bài", "ai", 20),  # capped at 20
            ("crawl ai 0 bài", "ai", 0),
        ],
    )
    def test_crawl_command_parses_keyword_and_count(
        self, command, expected_keyword, expected_max
    ):
        from crawler.crawler_service import CrawlerService

        out = CrawlerService.process_command(command)
        assert out["type"] == "crawl_response"
        assert out["_keyword"] == expected_keyword, f"keyword for {command!r}"
        assert out["_max_results"] == expected_max, f"max_results for {command!r}"
        assert out["text"] is None  # async signal

    def test_count_without_keyword_is_not_a_crawl_command(self):
        """'crawl 3 bài' leaves no keyword remainder → falls through, text=None."""
        from crawler.crawler_service import CrawlerService

        out = CrawlerService.process_command("crawl 3 bài")
        assert out["type"] == "crawl_response"
        assert out["text"] is None
        assert "_keyword" not in out

    def test_status_still_returns_text_reply(self):
        from crawler.crawler_service import CrawlerService

        out = CrawlerService.process_command("crawl status")
        assert out["type"] == "crawl_response"
        assert out["text"]

    def test_stop_still_returns_text_reply(self):
        from crawler.crawler_service import CrawlerService

        out = CrawlerService.process_command("crawl stop crawl_x")
        assert out["type"] == "crawl_response"
        assert out["text"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
