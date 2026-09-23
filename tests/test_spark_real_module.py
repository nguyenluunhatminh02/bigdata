"""
Real-module tests for src/processing/spark_processor.py.

The original test_spark_processor.py re-implements the logic by hand
(mirrored helpers) — it never imports the module, so coverage sits at
~32%. These tests import the *actual* module (pure Python functions;
no JVM needed — pyspark columns/udfs are fine to construct, we never
call getOrCreate) and exercise:

  - kafka_sasl_options()      (disabled → {}; enabled → jaas dict)
  - write_batch()             (empty skip; count/HDFS/ES success &
                               failures; metrics counters; unpersist)
  - write_dlq_batch()         (empty skip; success; SASL passthrough)
  - _shutdown()               (active/inactive queries, spark stop)
  - _get_memory_mb()          (psutil path, /proc fallback, 0.0 path)
  - _score_partition()        (client success; fallback en/vn paths)

Import strategy: module reads env at import time, so re-import under
patch.dict like the producer tests; pop from sys.modules afterwards.
"""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

MOD_PATH = "src.processing.spark_processor"


def _import_mod(env=None, *, clear=False):
    """Fresh import of spark_processor under optional env; pops afterwards."""
    with patch.dict(os.environ, env or {}, clear=clear):
        if MOD_PATH in sys.modules:
            del sys.modules[MOD_PATH]
        import importlib

        return importlib.import_module(MOD_PATH)


@pytest.fixture
def mod():
    """Import the real module, ensuring Kafka env vars default empty."""
    m = _import_mod(
        {
            "KAFKA_SASL_USERNAME": "",
            "KAFKA_SASL_PASSWORD": "",
            "BATCH_INTERVAL": "5 seconds",
        }
    )
    yield m
    sys.modules.pop(MOD_PATH, None)


# ---------------------------------------------------------------------------
# kafka_sasl_options
# ---------------------------------------------------------------------------


class TestKafkaSaslOptions:
    def test_disabled_returns_empty(self, mod):
        assert mod.KAFKA_SASL_ENABLED is False
        assert mod.kafka_sasl_options() == {}

    def test_enabled_builds_jaas_dict(self, mod):
        with patch.dict(
            os.environ,
            {"KAFKA_SASL_USERNAME": "user1", "KAFKA_SASL_PASSWORD": "s3cret"},
            clear=False,
        ):
            m = _import_mod()
            try:
                opts = m.kafka_sasl_options()
            finally:
                sys.modules.pop(MOD_PATH, None)
        assert opts["kafka.security.protocol"] == "SASL_PLAINTEXT"
        assert opts["kafka.sasl.mechanism"] == "SCRAM-SHA-512"
        assert 'username="user1" password="s3cret";' in opts["kafka.sasl.jaas.config"]

    def test_custom_protocol_and_mechanism(self, mod):
        with patch.dict(
            os.environ,
            {
                "KAFKA_SASL_USERNAME": "u",
                "KAFKA_SASL_PASSWORD": "p",
                "KAFKA_SECURITY_PROTOCOL": "SASL_SSL",
                "KAFKA_SASL_MECHANISM": "PLAIN",
            },
            clear=False,
        ):
            m = _import_mod()
            try:
                opts = m.kafka_sasl_options()
            finally:
                sys.modules.pop(MOD_PATH, None)
        assert opts["kafka.security.protocol"] == "SASL_SSL"
        assert opts["kafka.sasl.mechanism"] == "PLAIN"


# ---------------------------------------------------------------------------
# _shutdown
# ---------------------------------------------------------------------------


class TestShutdownReal:
    def test_stops_active_queries_and_spark(self, mod):
        active = MagicMock()
        active.isActive = True
        dlq = MagicMock()
        dlq.isActive = True
        spark = MagicMock()

        mod._active_query = active
        mod._dlq_query = dlq
        mod._spark = spark
        try:
            mod._shutdown()
        finally:
            mod._active_query = None
            mod._dlq_query = None
            mod._spark = None

        active.stop.assert_called_once()
        dlq.stop.assert_called_once()
        spark.stop.assert_called_once()

    def test_nothing_active_no_error(self, mod):
        mod._active_query = None
        mod._dlq_query = None
        mod._spark = None
        mod._shutdown()  # must not raise

    def test_inactive_queries_not_stopped(self, mod):
        active = MagicMock()
        active.isActive = False
        dlq = MagicMock()
        dlq.isActive = False
        spark = MagicMock()

        mod._active_query = active
        mod._dlq_query = dlq
        mod._spark = spark
        try:
            mod._shutdown()
        finally:
            mod._active_query = None
            mod._dlq_query = None
            mod._spark = None

        active.stop.assert_not_called()
        dlq.stop.assert_not_called()
        # spark still stopped (unconditional when not None)
        spark.stop.assert_called_once()


# ---------------------------------------------------------------------------
# write_batch
# ---------------------------------------------------------------------------


class TestWriteBatchReal:
    def test_empty_batch_skipped(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = []
        mod.write_batch(batch_df, 7)
        batch_df.cache.assert_not_called()
        batch_df.count.assert_not_called()
        batch_df.write.assert_not_called()

    def test_success_path_hdfs_and_es(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = [{"comment_id": "1"}]
        batch_df.count.return_value = 3
        # HDFS writer chain: batch_df.coalesce(1).write.mode("append").parquet(...)
        coalesced = MagicMock()
        batch_df.coalesce.return_value = coalesced
        hdfs_writer = MagicMock()
        coalesced.write.mode.return_value = hdfs_writer
        # ES writer chain: batch_df.write.format("es")...option()...option()...
        #                 ...mode("append").save()
        es_writer = MagicMock()
        es_writer.option.return_value = es_writer   # self-returning option chain
        es_writer.mode.return_value = es_writer
        batch_df.write = MagicMock()
        batch_df.write.format.return_value = es_writer

        # Reset counters and run
        mod._records_per_batch = 0
        mod._total_records = 0
        mod._batch_count = 0
        mod.write_batch(batch_df, 1)

        assert mod._records_per_batch == 3
        assert mod._total_records == 3
        assert mod._batch_count == 1
        coalesced.write.mode.assert_called_once_with("append")
        hdfs_writer.parquet.assert_called_once_with(mod.HDFS_PATH)
        es_writer.save.assert_called_once()
        batch_df.unpersist.assert_called_once()

    def test_hdfs_failure_does_not_block_es(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = [{"comment_id": "1"}]
        batch_df.count.return_value = 2
        coalesced = MagicMock()
        batch_df.coalesce.return_value = coalesced
        hdfs_writer = MagicMock()
        hdfs_writer.parquet.side_effect = Exception("HDFS down")
        coalesced.write.mode.return_value = hdfs_writer

        es_writer = MagicMock()
        es_writer.option.return_value = es_writer
        es_writer.mode.return_value = es_writer
        batch_df.write = MagicMock()
        batch_df.write.format.return_value = es_writer

        mod.write_batch(batch_df, 2)

        # ES still attempted, unpersist still called
        es_writer.save.assert_called_once()
        batch_df.unpersist.assert_called_once()

    def test_es_failure_not_propagated(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = [{"comment_id": "1"}]
        batch_df.count.return_value = 1
        coalesced = MagicMock()
        batch_df.coalesce.return_value = coalesced
        coalesced.write.mode.return_value = MagicMock()

        es_writer = MagicMock()
        es_writer.option.return_value = es_writer
        es_writer.mode.return_value = es_writer
        batch_df.write = MagicMock()
        batch_df.write.format.return_value = es_writer
        es_writer.save.side_effect = Exception("ES down")

        mod.write_batch(batch_df, 3)
        # Must not raise
        batch_df.unpersist.assert_called_once()

    def test_count_failure_counts_as_negative(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = [{"comment_id": "1"}]
        batch_df.count.side_effect = Exception("count failed")
        coalesced = MagicMock()
        batch_df.coalesce.return_value = coalesced
        coalesced.write.mode.return_value = MagicMock()
        es_writer = MagicMock()
        es_writer.option.return_value = es_writer
        es_writer.mode.return_value = es_writer
        batch_df.write = MagicMock()
        batch_df.write.format.return_value = es_writer

        mod.write_batch(batch_df, 4)
        assert mod._total_records == 0  # max(-1,0)=0
        assert mod._batch_count == 1


# ---------------------------------------------------------------------------
# write_dlq_batch
# ---------------------------------------------------------------------------


class TestWriteDlqReal:
    def test_empty_skipped(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = []
        mod.write_dlq_batch(batch_df, 5)
        batch_df.selectExpr.assert_not_called()
        batch_df.write.assert_not_called()

    def test_success_path(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = [{"comment_id": "bad1"}]
        batch_df.count.return_value = 1
        # Chain: batch_df.selectExpr(...).write.format("kafka")...
        selector = MagicMock()
        batch_df.selectExpr.return_value = selector
        dlq_writer = MagicMock()
        dlq_writer.option.return_value = dlq_writer  # .option() x2 chain
        dlq_writer.mode.return_value = dlq_writer
        selector.write.format.return_value = dlq_writer

        mod.KAFKA_SASL_ENABLED = False
        mod.write_dlq_batch(batch_df, 6)
        dlq_writer.save.assert_called_once()
        # options() must not be called when SASL disabled
        dlq_writer.options.assert_not_called()
        selector.write.format.assert_called_once_with("kafka")

    def test_failure_not_propagated(self, mod):
        batch_df = MagicMock()
        batch_df.head.return_value = [{"comment_id": "bad1"}]
        batch_df.count.return_value = 1
        selector = MagicMock()
        batch_df.selectExpr.return_value = selector
        dlq_writer = MagicMock()
        dlq_writer.option.return_value = dlq_writer
        dlq_writer.options.return_value = dlq_writer
        dlq_writer.mode.return_value = dlq_writer
        selector.write.format.return_value = dlq_writer
        dlq_writer.save.side_effect = Exception("kafka down")

        mod.write_dlq_batch(batch_df, 7)
        # Must not raise


# ---------------------------------------------------------------------------
# _get_memory_mb
# ---------------------------------------------------------------------------


class TestMemoryHelper:
    def test_psutil_branch(self, mod):
        fake_proc = MagicMock()
        fake_proc.memory_info.return_value = MagicMock(rss=52428800)  # 50 MB
        with patch.dict(sys.modules, {"psutil": MagicMock(Process=lambda: fake_proc)}):
            # Import module fresh so its `import psutil` sees the fake
            m = _import_mod()
            try:
                assert m._get_memory_mb() == 50.0
            finally:
                sys.modules.pop(MOD_PATH, None)
        sys.modules.pop("psutil", None)  # restore real psutil if any

    def test_proc_fallback(self, mod):
        # No psutil; /proc/self/status with VmRSS line
        fake_status = "VmRSS:\t102400 kB\n"
        with patch.dict(sys.modules, {"psutil": None}):
            with patch("builtins.open", new_callable=lambda: _FakeOpen(fake_status)):
                m = _import_mod()
                try:
                    assert m._get_memory_mb() == 100.0
                finally:
                    sys.modules.pop(MOD_PATH, None)
        sys.modules.pop("psutil", None)

    def test_proc_unreadable_returns_zero(self, mod):
        # Path-aware fake: only /proc/self/status fails; real open elsewhere
        # (import machinery re-reads sources under encoding='utf-8').
        real_open = open
        exception = OSError("no /proc")

        def fake_open(path, *a, **k):
            if path == "/proc/self/status":
                raise exception
            return real_open(path, *a, **k)

        with patch.dict(sys.modules, {"psutil": None}):
            with patch("builtins.open", side_effect=fake_open):
                m = _import_mod()
                try:
                    assert m._get_memory_mb() == 0.0
                finally:
                    sys.modules.pop(MOD_PATH, None)
        sys.modules.pop("psutil", None)


class _FakeOpen:
    def __init__(self, content):
        self._content = content

    def __call__(self, *args, **kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._content

    def __iter__(self):
        return iter(self._content.splitlines(keepends=True))


# ---------------------------------------------------------------------------
# _score_partition
# ---------------------------------------------------------------------------


class TestScorePartition:
    def _make_rows(self, texts):
        """Build pure-python Row input (as passed by rdd.mapPartitions)."""
        from pyspark.sql import Row

        return [
            Row(comment_id=f"c{i}", author="u", body=b, cleaned_body=b, created_utc=0.0)
            for i, b in enumerate(texts)
        ]

    def test_client_success_path(self, mod):
        """One predict call per partition; rows get score/label/language."""
        client = MagicMock()
        client.predict.return_value = [
            {"score": 0.5, "label": "positive", "language": "en"},
            {"score": -0.5, "label": "negative", "language": "vn"},
            {"score": 0.0, "label": "neutral", "language": "en"},
        ]
        with patch.object(mod, "get_client", return_value=client):
            out = list(mod._score_partition(self._make_rows(["nice one", "chet", "ok"])))

        assert client.predict.call_count == 1
        assert len(out) == 3
        assert [r["sentiment_score"] for r in out] == [0.5, -0.5, 0.0]
        assert [r["sentiment_label"] for r in out] == ["positive", "negative", "neutral"]
        assert [r["comment_id"] for r in out] == ["c0", "c1", "c2"]
        assert [r["language"] for r in out] == ["en", "vn", "en"]

    def test_client_failure_falls_back(self, mod):
        """If predict raises, fallback to vader/underthesea per language."""
        client = MagicMock()
        client.predict.side_effect = Exception("nlp down")

        vader_result = {"score": 0.1, "label": "positive", "language": "en"}
        vn_result = {"score": -0.2, "label": "negative", "language": "vn"}

        mod.detect_language = MagicMock(side_effect=["en", "vn"])
        mod.VN = "vn"
        mod.vader_sentiment = MagicMock(return_value=vader_result)
        mod.underthesea_sentiment = MagicMock(return_value=vn_result)

        with patch.object(mod, "get_client", return_value=client):
            out = list(mod._score_partition(self._make_rows(["hello", "tốt quá"])))

        assert len(out) == 2
        assert [r["sentiment_score"] for r in out] == [0.1, -0.2]
        assert [r["sentiment_label"] for r in out] == ["positive", "negative"]

    def test_fallback_preserves_lengths(self, mod):
        """Fallback must produce one score per input even for empty/long text."""
        client = MagicMock()
        client.predict.side_effect = Exception("nlp down")
        mod.detect_language = MagicMock(side_effect=["en", "vn", "en"])
        mod.VN = "vn"
        mod.vader_sentiment = MagicMock(return_value={"score": 0.0, "label": "neutral", "language": "en"})
        mod.underthesea_sentiment = MagicMock(return_value={"score": 0.0, "label": "neutral", "language": "vn"})

        with patch.object(mod, "get_client", return_value=client):
            out = list(mod._score_partition(self._make_rows(["one", "hai", "ba"])))

        assert len(out) == 3
        assert [r["sentiment_label"] for r in out] == ["neutral", "neutral", "neutral"]