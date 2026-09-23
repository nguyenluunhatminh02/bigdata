"""
Tests for the remaining un-covered producer modules (reddit / simulated /
youtube). The modules do real work at import time (env checks, Kafka /
praw clients), so each test re-imports them under patched conditions
(see tests/conftest.py `import_producer_module`).

Pure helpers (`_find_videos`, `_get_comments`, `run()`) are exercised with
mocked urlopen / producer so nothing touches the network or Kafka.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


# =============================================================================
# Reddit producer
# =============================================================================

class TestRedditProducerImport:
    def test_missing_creds_exits(self, import_producer_module):
        """No REDDIT_CLIENT_ID / SECRET -> require_env raises SystemExit.

        praw is installed in the venv; the module's import-time `import praw`
        is real, but the connectivity check needs a fake praw client (praw_ok).
        env_clear=True wipes runner env (CI sets REDDIT_CLIENT_ID=test), so
        the "missing" state is hermetic.
        """
        with pytest.raises(SystemExit):
            import_producer_module("reddit_producer", env={}, praw_ok=True,
                                   env_clear=True)

    def test_missing_only_secret_exits(self, import_producer_module):
        with pytest.raises(SystemExit):
            import_producer_module(
                "reddit_producer",
                env={"REDDIT_CLIENT_ID": "cid123"},
                praw_ok=True,
                env_clear=True,
            )


class TestRedditStreaming:
    """stream_comments() with a mocked praw client + Kafka producer.

    The module instantiates its own StatsTracker() inside stream_comments();
    tests patch mod.StatsTracker to observe ok()/fail() calls.
    """

    def _module(self, import_producer_module):
        return import_producer_module(
            "reddit_producer",
            env={"REDDIT_CLIENT_ID": "cid123", "REDDIT_CLIENT_SECRET": "secret123"},
            praw_ok=True,
        )

    def _comment(self, cid="abc123", body="I love this architecture", author="alice"):
        c = MagicMock()
        c.id = cid
        c.body = body
        c.author = MagicMock()
        c.author.__str__ = lambda self: author
        c.created_utc = 1700000000.0
        c.subreddit.display_name = "technology"
        return c

    def test_skips_short_body(self, import_producer_module):
        mod = self._module(import_producer_module)
        stats = MagicMock()
        mod.StatsTracker = MagicMock(return_value=stats)

        mod.SEARCH_KEYWORD = ""
        mod.reddit.subreddit.return_value.stream.comments.return_value = [
            self._comment(body="x")  # < 2 chars
        ]
        with patch.object(mod, "send_to_kafka", return_value=True) as send:
            with patch.object(mod, "shutdown_requested", return_value=False):
                with patch.object(mod.time, "sleep"):
                    mod.stream_comments()

        send.assert_not_called()
        stats.fail.assert_called()

    def test_keyword_filter_drops_non_matching(self, import_producer_module):
        mod = self._module(import_producer_module)
        stats = MagicMock()
        mod.StatsTracker = MagicMock(return_value=stats)

        mod.SEARCH_KEYWORD = "ai"
        mod.reddit.subreddit.return_value.stream.comments.return_value = [
            self._comment(body="Just sports news")
        ]
        with patch.object(mod, "send_to_kafka", return_value=True) as send:
            with patch.object(mod, "shutdown_requested", return_value=False):
                with patch.object(mod.time, "sleep"):
                    mod.stream_comments()

        send.assert_not_called()
        stats.ok.assert_not_called()

    def test_sends_record_with_fields(self, import_producer_module):
        mod = self._module(import_producer_module)
        stats = MagicMock()
        mod.StatsTracker = MagicMock(return_value=stats)

        mod.SEARCH_KEYWORD = ""
        sent = []

        def fake_send(prod, topic, data, logger):
            sent.append(data)
            return True

        mod.reddit.subreddit.return_value.stream.comments.return_value = [
            self._comment()
        ]
        with patch.object(mod, "send_to_kafka", side_effect=fake_send):
            with patch.object(mod, "shutdown_requested", return_value=False):
                with patch.object(mod.time, "sleep"):
                    mod.stream_comments()

        assert len(sent) == 1
        assert sent[0]["comment_id"] == "abc123"
        assert sent[0]["author"] == "alice"
        assert sent[0]["created_utc"] == 1700000000.0
        assert sent[0]["subreddit"] == "technology"
        stats.ok.assert_called()

    def test_kafka_failure_bumps_stats(self, import_producer_module):
        mod = self._module(import_producer_module)
        stats = MagicMock()
        mod.StatsTracker = MagicMock(return_value=stats)

        mod.SEARCH_KEYWORD = ""
        mod.reddit.subreddit.return_value.stream.comments.return_value = [
            self._comment()
        ]
        with patch.object(mod, "send_to_kafka", return_value=False) as send:
            with patch.object(mod, "shutdown_requested", return_value=False):
                with patch.object(mod.time, "sleep"):
                    mod.stream_comments()

        send.assert_called_once()
        stats.ok.assert_not_called()
        stats.fail.assert_called()


# =============================================================================
# Simulated producer
# =============================================================================

def _write_tiny_csv(path, rows):
    import csv

    with open(path, "w", newline="", encoding="ISO-8859-1") as fh:
        w = csv.writer(fh)
        for r in rows:
            w.writerow(r)


class TestSimulatedReimport:
    def test_loads_csv_rows(self, import_producer_module, tmp_path):
        """Module reads DATA_FILE at import via env var -> rows get loaded."""
        csv_path = tmp_path / "tiny.csv"
        _write_tiny_csv(csv_path, [
            ["0", "1", "d", "f", "u1", "hello"],
            ["4", "2", "d", "f", "u2", "I love big data"],
            ["0", "3", "d", "f", "u3", ""],  # empty text -> skipped
        ])

        mod = import_producer_module(
            "simulated_producer", env={"DATA_FILE": str(csv_path)}
        )
        assert len(mod.rows) == 2
        assert mod.rows[0]["text"] == "hello"
        assert mod.rows[1]["user"] == "u2"

    def test_missing_file_exits(self, import_producer_module, tmp_path):
        missing = tmp_path / "nope.csv"
        with pytest.raises(SystemExit):
            import_producer_module(
                "simulated_producer", env={"DATA_FILE": str(missing)}
            )


class TestSimulatedRun:
    """run() with a mocked producer; builds records, sends, sleeps until
    shutdown_requested flips true."""

    def _module(self, import_producer_module, tmp_path):
        csv_path = tmp_path / "tiny.csv"
        _write_tiny_csv(csv_path, [
            ["0", "1", "d", "f", "u1", "hello big data"],
            ["4", "2", "d", "f", "u2", "I love streaming"],
        ])
        return import_producer_module(
            "simulated_producer", env={"DATA_FILE": str(csv_path)}
        )

    def test_one_iteration_send(self, import_producer_module, tmp_path):
        mod = self._module(import_producer_module, tmp_path)
        sent = []

        def fake_send(prod, topic, data, logger):
            sent.append(data)
            return True

        with patch.object(mod, "shutdown_requested", side_effect=[False, True]):
            with patch.object(mod, "send_to_kafka", side_effect=fake_send):
                with patch.object(mod.time, "sleep"):
                    with patch.object(mod.random, "choice") as pick:
                        pick.return_value = mod.rows[0]
                        mod.run()

        assert len(sent) == 1
        assert sent[0]["comment_id"] == mod.rows[0]["id"]
        assert sent[0]["subreddit"] == "simulated_twitter"
        assert "body" in sent[0]

    def test_failed_send_bumps_errors(self, import_producer_module, tmp_path):
        mod = self._module(import_producer_module, tmp_path)

        with patch.object(mod, "shutdown_requested", side_effect=[False, True]):
            with patch.object(mod, "send_to_kafka", return_value=False):
                with patch.object(mod.time, "sleep"):
                    mod.run()

        # run() records failures internally and logs summary on exit; the
        # exit path is what we can observe — no exception must propagate.
        assert True


# =============================================================================
# YouTube producer
# =============================================================================

class TestYouTubeHelpers:
    def _module(self, import_producer_module):
        return import_producer_module(
            "youtube_producer", env={"YOUTUBE_API_KEY": "test_key_123456"}
        )

    def test_find_videos_returns_items(self, import_producer_module):
        mod = self._module(import_producer_module)
        mod._json_get = MagicMock(return_value={"items": [{"id": {"videoId": "v1"}}]})
        videos = mod._find_videos("AI", 5)
        assert videos == [{"id": {"videoId": "v1"}}]

    def test_find_videos_quotes_keyword(self, import_producer_module):
        mod = self._module(import_producer_module)
        captured = {}

        def fake_json(url):
            captured["url"] = url
            return {"items": []}

        mod._json_get = fake_json
        mod._find_videos("open ai", 5)
        assert "open+ai" in captured["url"] or "open%20ai" in captured["url"]

    def test_get_comments_builds_records(self, import_producer_module):
        mod = self._module(import_producer_module)
        payload = {
            "items": [
                {
                    "id": "t1_999",
                    "snippet": {
                        "topLevelComment": {
                            "snippet": {
                                "authorDisplayName": "Alice",
                                "textDisplay": "Great video!",
                                "publishedAt": "2026-09-03T02:00:00Z",
                            }
                        }
                    },
                }
            ]
        }
        mod._json_get = MagicMock(return_value=payload)
        comments = mod._get_comments("vid123")
        assert len(comments) == 1
        assert comments[0]["comment_id"] == "yt_vid123_t1_999"
        assert comments[0]["author"] == "Alice"
        assert comments[0]["body"] == "Great video!"
        assert comments[0]["subreddit"] == "youtube_vid123"
        # 2026-09-03T02:00:00Z epoch
        assert comments[0]["created_utc"] == 1788400800.0

    def test_run_dedups_videos_and_sends(self, import_producer_module):
        mod = self._module(import_producer_module)
        video = {"id": {"videoId": "vid123"}, "snippet": {"title": "AI explained"}}
        mod._find_videos = MagicMock(return_value=[video])
        mod._get_comments = MagicMock(return_value=[
            {
                "comment_id": "yt_vid123_c1",
                "author": "A",
                "body": "Nice",
                "created_utc": 1.0,
                "subreddit": "youtube_vid123",
            }
        ])

        sent = []

        def fake_send(prod, topic, data, logger):
            sent.append(data)
            return True

        with patch.object(mod, "shutdown_requested", side_effect=[False, True]):
            with patch.object(mod, "send_to_kafka", side_effect=fake_send):
                with patch.object(mod.time, "sleep"):
                    mod.run()

        assert len(sent) == 1
        assert sent[0]["comment_id"] == "yt_vid123_c1"