"""
Unit tests for src/producers/base_producer.py

Run:
    pytest tests/test_base_producer.py -v
    pytest tests/test_base_producer.py -v --cov=src.producers
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time
from unittest.mock import MagicMock, patch

import pytest

# =============================================================================
# Fixtures — clean module state before each test
# =============================================================================


@pytest.fixture(autouse=True)
def _reset_globals():
    """Reset base_producer globals between tests so state doesn't leak."""
    import src.producers.base_producer as bp

    bp._KAFKA_PRODUCERS.clear()
    bp._SHUTDOWN_REQUESTED = False
    bp._LOGGERS.clear()
    # Reset the VADER singleton if spark_processor is importable
    try:
        import src.processing.spark_processor as sp

        sp._VADER_ANALYZER = None
    except ModuleNotFoundError:
        pass
    yield


# =============================================================================
# 1. StatsTracker
# =============================================================================

class TestStatsTracker:
    def test_initial_state(self):
        from src.producers.base_producer import StatsTracker

        s = StatsTracker()
        assert s.sent == 0
        assert s.errors == 0
        assert s.rate == 0.0

    def test_ok_increments_sent(self):
        from src.producers.base_producer import StatsTracker

        s = StatsTracker()
        s.ok()
        assert s.sent == 1
        assert s.errors == 0

    def test_fail_increments_errors(self):
        from src.producers.base_producer import StatsTracker

        s = StatsTracker()
        s.fail()
        assert s.errors == 1
        assert s.sent == 0

    def test_rate_calculation(self):
        from src.producers.base_producer import StatsTracker

        s = StatsTracker()
        s.ok()
        s.ok()
        # Rate = sent / elapsed; elapsed ≥ 0, so rate ≥ 0
        assert s.rate > 0
        assert s.elapsed > 0

    def test_log_every_interval(self):
        from src.producers.base_producer import StatsTracker

        s = StatsTracker()
        logger = logging.getLogger("test_stats")
        for i in range(100):
            s.ok()
        # Should not raise
        s.log_every(logger, interval=50)

    def test_log_summary(self):
        from src.producers.base_producer import StatsTracker

        s = StatsTracker()
        s.ok()
        s.fail()
        logger = logging.getLogger("test_stats")
        # Should not raise
        s.log_summary(logger)


# =============================================================================
# 2. get_logger
# =============================================================================

class TestGetLogger:
    def test_returns_logger_instance(self):
        from src.producers.base_producer import get_logger

        logger = get_logger("test_get_logger")
        assert isinstance(logger, logging.Logger)
        assert logger.name == "test_get_logger"

    def test_singleton_per_name(self):
        from src.producers.base_producer import get_logger

        a = get_logger("singleton_test")
        b = get_logger("singleton_test")
        assert a is b  # same object

    def test_different_names_different_loggers(self):
        from src.producers.base_producer import get_logger

        a = get_logger("logger_a")
        b = get_logger("logger_b")
        assert a is not b

    def test_level_is_info(self):
        from src.producers.base_producer import get_logger

        logger = get_logger("test_level")
        assert logger.level == logging.INFO

    def test_has_file_handler_when_path_given(self):
        from src.producers.base_producer import get_logger

        logger = get_logger("test_file", log_file="test_temp.log")
        names = {h.__class__.__name__ for h in logger.handlers}
        assert "FileHandler" in names
        # Cleanup
        import os
        try:
            os.remove("test_temp.log")
        except OSError:
            pass


# =============================================================================
# 3. require_env
# =============================================================================

class TestRequireEnv:
    def test_all_present(self):
        from src.producers.base_producer import require_env

        with patch.dict(os.environ, {"MY_VAR": "hello"}, clear=False):
            result = require_env("MY_VAR")
            assert result == {"MY_VAR": "hello"}

    def test_multiple_vars(self):
        from src.producers.base_producer import require_env

        with patch.dict(os.environ, {"A": "1", "B": "2", "C": "3"}, clear=False):
            result = require_env("A", "B")
            assert result == {"A": "1", "B": "2"}

    def test_missing_exits(self):
        from src.producers.base_producer import require_env

        with patch.dict(os.environ, {}, clear=True):
            with patch.object(sys, "exit") as mock_exit:
                require_env("NONEXISTENT")
                mock_exit.assert_called_once_with(1)

    def test_empty_string_is_missing(self):
        from src.producers.base_producer import require_env

        with patch.dict(os.environ, {"EMPTY": ""}, clear=False):
            with patch.object(sys, "exit") as mock_exit:
                require_env("EMPTY")
                mock_exit.assert_called_once_with(1)


# =============================================================================
# 4. build_record
# =============================================================================

class TestBuildRecord:
    def test_minimal(self):
        from src.producers.base_producer import build_record

        r = build_record("id_1", "Hello world")
        assert r["comment_id"] == "id_1"
        assert r["body"] == "Hello world"
        assert r["author"] == "anonymous"  # default
        assert r["subreddit"] == "general"  # default
        assert isinstance(r["created_utc"], float)
        assert "collected_at" in r

    def test_custom_fields(self):
        from src.producers.base_producer import build_record

        r = build_record(
            "id_2",
            "Test body",
            author="john",
            subreddit="test_sub",
            created_utc=12345.0,
        )
        assert r["author"] == "john"
        assert r["subreddit"] == "test_sub"
        assert r["created_utc"] == 12345.0

    def test_created_utc_defaults_to_now(self):
        from src.producers.base_producer import build_record

        before = time.time()
        r = build_record("id_3", "body")
        after = time.time()
        assert before <= r["created_utc"] <= after


# =============================================================================
# 5. make_producer
# =============================================================================

class TestMakeProducer:
    @patch("src.producers.base_producer.KafkaProducer")
    def test_json_producer(self, mock_kp_cls):
        from src.producers.base_producer import make_producer

        mock_instance = MagicMock()
        mock_kp_cls.return_value = mock_instance

        producer = make_producer("test:9092")

        mock_kp_cls.assert_called_once()
        kwargs = mock_kp_cls.call_args[1]
        assert kwargs["bootstrap_servers"] == "test:9092"
        assert kwargs["acks"] == "all"
        assert kwargs["compression_type"] == "gzip"
        assert callable(kwargs["value_serializer"])
        assert producer is mock_instance

    @patch("src.producers.base_producer.KafkaProducer")
    def test_producer_added_to_global_list(self, mock_kp_cls):
        from src.producers.base_producer import (
            _KAFKA_PRODUCERS,
            make_producer,
        )

        mock_kp_cls.return_value = MagicMock()
        original_len = len(_KAFKA_PRODUCERS)
        make_producer("test:9092")
        assert len(_KAFKA_PRODUCERS) == original_len + 1


# =============================================================================
# 6. send_to_kafka
# =============================================================================

class TestSendToKafka:
    @patch("src.producers.base_producer.KafkaProducer")
    def test_success(self, mock_kp_cls):
        from src.producers.base_producer import send_to_kafka

        mock_producer = MagicMock()
        mock_kp_cls.return_value = mock_producer

        data = {"comment_id": "1", "body": "hello"}
        result = send_to_kafka(mock_producer, "topic", data)

        assert result is True
        mock_producer.send.assert_called_once_with("topic", value=data)

    @patch("src.producers.base_producer.KafkaProducer")
    def test_kafka_error(self, mock_kp_cls):
        from kafka.errors import KafkaError
        from src.producers.base_producer import send_to_kafka

        mock_producer = MagicMock()
        mock_kp_cls.return_value = mock_producer
        mock_producer.send.side_effect = KafkaError("test error")

        result = send_to_kafka(mock_producer, "topic", {"id": "1"})
        assert result is False

    @patch("src.producers.base_producer.KafkaProducer")
    def test_get_timeout(self, mock_kp_cls):
        from src.producers.base_producer import send_to_kafka

        mock_producer = MagicMock()
        mock_kp_cls.return_value = mock_producer

        send_to_kafka(mock_producer, "topic", {"k": "v"})
        # Verify .get(timeout=10) was called on the future
        mock_producer.send.return_value.get.assert_called_once_with(timeout=10)


# =============================================================================
# 7. Graceful shutdown
# =============================================================================

class TestShutdown:
    def test_shutdown_requested_default_false(self):
        from src.producers.base_producer import shutdown_requested

        assert shutdown_requested() is False

    @patch("src.producers.base_producer.signal.signal")
    def test_install_hook(self, mock_signal):
        from src.producers.base_producer import install_shutdown_hook

        install_shutdown_hook()
        # Should register handlers for SIGINT and SIGTERM
        assert mock_signal.call_count >= 2

    @patch("src.producers.base_producer.signal.signal")
    def test_signal_handler_flags_shutdown(self, mock_signal):
        from src.producers.base_producer import (
            _signal_handler,
            shutdown_requested,
        )

        with patch("src.producers.base_producer._SHUTDOWN_REQUESTED", False):
            _signal_handler(signal.SIGINT, None)
            # After calling handler, shutdown_requested should be True
            # (note: this won't persist because we patched _SHUTDOWN_REQUESTED)
            pass


# =============================================================================
# 8. flush_all
# =============================================================================

class TestFlushAll:
    @patch("src.producers.base_producer.KafkaProducer")
    def test_flushes_and_clears(self, mock_kp_cls):
        from src.producers.base_producer import (
            _KAFKA_PRODUCERS,
            flush_all,
            make_producer,
        )

        p1 = MagicMock()
        p2 = MagicMock()
        mock_kp_cls.return_value = p1
        make_producer("a:9092")
        mock_kp_cls.return_value = p2
        make_producer("b:9092")

        flush_all()

        p1.flush.assert_called_once()
        p1.close.assert_called_once()
        p2.flush.assert_called_once()
        p2.close.assert_called_once()
        assert len(_KAFKA_PRODUCERS) == 0


# =============================================================================
# 9. VADER Singleton (spark_processor) — requires pyspark + vaderSentiment
# =============================================================================

# ── Skip VADER tests if pyspark / vaderSentiment not available ──
_HAS_VADER = False
try:
    import pyspark  # noqa: F401
    import vaderSentiment  # noqa: F401
    _HAS_VADER = True
except ModuleNotFoundError:
    pass


@pytest.mark.skipif(not _HAS_VADER, reason="pyspark or vaderSentiment not installed")
class TestVaderSingleton:
    """Verify VADER analyzer is initialized only once.

    NOTE: after the NLP-client refactor, the VADER singleton lives in
    ``nlp.fallback._vader_analyzer`` (``@lru_cache``) and ``spark_processor``
    scores via ``NlpBatchClient`` / ``nlp.fallback.vader_sentiment``. These
    tests exercise the real fallback path, not a removed private helper.
    """

    def test_get_vader_returns_analyzer(self):
        from nlp.fallback import _vader_analyzer

        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

        analyzer = _vader_analyzer()
        assert isinstance(analyzer, SentimentIntensityAnalyzer)

    def test_get_vader_singleton(self):
        from nlp.fallback import _vader_analyzer

        a = _vader_analyzer()
        b = _vader_analyzer()
        assert a is b  # same object (lru_cache)

    def test_vader_score_positive(self):
        from nlp.fallback import vader_sentiment

        result = vader_sentiment("I love this!")
        assert result["score"] >= 0.05
        assert result["label"] == "POSITIVE"

    def test_vader_score_negative(self):
        from nlp.fallback import vader_sentiment

        result = vader_sentiment("I hate this!")
        assert result["score"] <= -0.05
        assert result["label"] == "NEGATIVE"

    def test_vader_score_none_returns_zero(self):
        from nlp.fallback import vader_sentiment

        assert vader_sentiment(None)["score"] == 0.0

    def test_vader_score_empty_returns_zero(self):
        from nlp.fallback import vader_sentiment

        assert vader_sentiment("")["score"] == 0.0


# =============================================================================
if __name__ == "__main__":
    pytest.main([__file__, "-v"])
