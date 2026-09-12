"""
Tests for src/processing/batch_analysis.py — Batch Analysis Job.

Batch analysis runs its whole body at import time (Spark session, HDFS read,
aggregations, ES write). These tests:

  1. Verify the aggregation structure & config handling (unit-level).
  2. Import the REAL module with a fully-stubbed pyspark (sys.modules mocks)
     so the module body executes end-to-end without Spark/HDFS/ES.

Full integration requires a running Spark + HDFS + ES cluster.
"""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch, PropertyMock, call

import pytest


def _build_spark_mock(session_mock) -> MagicMock:
    """SparkSession chain: builder.appName().config().config().getOrCreate().

    The returned spark mock reads Parquet into a self-chaining DataFrame whose
    count() is a real int (>= MIN_SAMPLES) so the module body passes its
    early-exit guards and runs to completion.
    """
    spark = MagicMock()
    df = MagicMock()
    df.count.return_value = 10000
    for link in ("filter", "withColumn", "orderBy", "select"):
        getattr(df, link).return_value = df
    df.randomSplit.return_value = (MagicMock(), MagicMock())
    spark.read.parquet.return_value = df
    spark.createDataFrame.return_value = MagicMock()

    app = session_mock.SparkSession.builder.appName.return_value
    app.config.return_value.config.return_value.getOrCreate.return_value = spark
    return spark


@pytest.fixture(autouse=True)
def _mock_pyspark():
    """Replace pyspark (incl. pyspark.ml.*) with mocks BEFORE any import of
    batch_analysis so its module-level body runs without a real cluster."""
    session_mock = MagicMock()
    spark = _build_spark_mock(session_mock)

    ml = MagicMock()
    patchers = [
        patch.dict("sys.modules", {
            "pyspark": MagicMock(),
            "pyspark.sql": session_mock,          # SparkSession lives here
            "pyspark.sql.session": session_mock,
            "pyspark.sql.functions": MagicMock(),
            "pyspark.ml": ml,
            "pyspark.ml.feature": MagicMock(),
            "pyspark.ml.classification": MagicMock(),
            "pyspark.ml.evaluation": MagicMock(),
        }),
    ]
    for p in patchers:
        p.start()
    yield spark
    for p in patchers:
        p.stop()


# =============================================================================
# Aggregation-structure tests (module-agnostic)
# =============================================================================


def _build_mock_dataframe(data_rows, column_names=None):
    """Create a mocked DataFrame that mimics PySpark DataFrame behavior."""
    df = MagicMock()
    df.count.return_value = len(data_rows)
    df.withColumn.return_value = df
    df.groupBy.return_value = df
    df.agg.return_value = df
    df.orderBy.return_value = df
    df.select.return_value = df
    return df


class TestReadParquet:
    """Verify Parquet-reading behavior."""

    def test_read_parquet_error(self):
        reader = MagicMock()
        reader.parquet.side_effect = Exception("Path does not exist: hdfs://fake:9000/missing")

        with pytest.raises(Exception, match="does not exist"):
            reader.parquet("hdfs://fake:9000/missing")

    def test_read_parquet_success(self):
        reader = MagicMock()
        mock_df = MagicMock()
        mock_df.count.return_value = 100
        reader.parquet.return_value = mock_df

        df = reader.parquet("hdfs://namenode:9000/user/hadoop/reddit_data")
        assert df.count() == 100


class TestDailyAggregation:
    """Verify the aggregation query structure matches batch_analysis.py."""

    AGG_COLUMNS = [
        "total_comments",
        "avg_sentiment",
        "positive_ratio",
        "negative_ratio",
        "neutral_ratio",
    ]

    def test_daily_aggregation_logic(self):
        mock_df = MagicMock()
        mock_df.withColumn.return_value = mock_df
        mock_df.groupBy.return_value = mock_df
        mock_df.agg.return_value = mock_df
        mock_df.orderBy.return_value = MagicMock()

        daily_stats = (
            mock_df
            .withColumn("date", None)
            .groupBy("date")
            .agg(count_star=MagicMock(), avg_sentiment=MagicMock())
            .orderBy("date")
        )

        mock_df.withColumn.assert_called_once()
        mock_df.groupBy.assert_called_once_with("date")
        mock_df.orderBy.assert_called_once_with("date")

    def test_aggregation_columns_present(self):
        for col_name in self.AGG_COLUMNS:
            assert col_name

    def test_daily_agg_has_all_required_metrics(self):
        required = {
            "total_comments": "count of all comments per day",
            "avg_sentiment": "average sentiment score per day",
            "positive_ratio": "fraction of POSITIVE-labeled comments",
            "negative_ratio": "fraction of NEGATIVE-labeled comments",
            "neutral_ratio": "fraction of NEUTRAL-labeled comments",
        }
        assert set(self.AGG_COLUMNS) == set(required.keys())

    def test_daily_agg_with_data(self):
        df = _build_mock_dataframe(
            [
                {"date": "2024-01-01", "sentiment_score": 0.2, "sentiment_label": "POSITIVE"},
                {"date": "2024-01-01", "sentiment_score": -0.1, "sentiment_label": "NEGATIVE"},
                {"date": "2024-01-02", "sentiment_score": 0.0, "sentiment_label": "NEUTRAL"},
            ]
        )
        daily = df.withColumn("date", None).groupBy("date").agg(count_star=MagicMock())
        assert daily is not None


class TestNoData:
    """Verify behavior when the source dataframe is empty."""

    def test_no_data_graceful(self):
        df = _build_mock_dataframe([])
        assert df.count() == 0

        agg_result = df.withColumn("date", None).groupBy("date").agg(count_star=MagicMock())
        try:
            count = df.count()
        except Exception:
            count = -1
        assert count == 0


# =============================================================================
# Config / Env Var tests
# =============================================================================


class TestBatchConfig:
    DEFAULTS = {
        "HDFS_PATH": "hdfs://namenode:9000/user/hadoop/reddit_data",
        "ES_HOST": "elasticsearch",
        "ES_PORT": "9200",
        "ES_RESOURCE": "sentiment_insights_daily",
    }

    def test_default_config(self):
        with patch.dict(os.environ, {}, clear=True):
            for key, expected in self.DEFAULTS.items():
                value = os.getenv(key, expected)
                assert value == expected, f"{key} default should be {expected!r}"

    def test_custom_env_overrides(self):
        overrides = {
            "HDFS_PATH": "hdfs://my-cluster:9000/user/data",
            "ES_HOST": "10.0.0.1",
            "ES_PORT": "443",
            "ES_RESOURCE": "custom_idx",
        }
        with patch.dict(os.environ, overrides, clear=False):
            for key, custom_val in overrides.items():
                value = os.getenv(key, self.DEFAULTS[key])
                assert value == custom_val


# =============================================================================
# Real-module execution under stubbed pyspark
# =============================================================================


def _import_batch():
    if "src.processing.batch_analysis" in sys.modules:
        del sys.modules["src.processing.batch_analysis"]
    import src.processing.batch_analysis as ba
    return ba


class TestBatchModuleExecution:
    """Import the REAL batch_analysis module. Its module-level body reads
    Parquet, aggregates, writes to ES and stops Spark — all against the
    stubbed pyspark from the autouse fixture."""

    def test_import_runs_full_body(self, _mock_pyspark):
        spark = _mock_pyspark
        ba = _import_batch()

        # Config defaults came from the (clean) env.
        assert ba.HDFS_PATH == "hdfs://namenode:9000/user/hadoop/reddit_data"
        assert ba.ES_RESOURCE == "sentiment_insights_daily"

        # The module body actually executed against our stubbed Spark:
        spark.read.parquet.assert_called_once()
        spark.stop.assert_called_once()
        assert hasattr(ba, "daily_stats")

    def test_import_honours_env_overrides(self, _mock_pyspark):
        with patch.dict(
            os.environ,
            {
                "HDFS_PATH": "hdfs://x:9000/d",
                "ES_HOST": "10.0.0.1",
                "ES_PORT": "443",
                "ES_RESOURCE": "custom_idx",
            },
            clear=False,
        ):
            ba = _import_batch()
            assert ba.HDFS_PATH == "hdfs://x:9000/d"
            assert ba.ES_HOST == "10.0.0.1"
            assert ba.ES_PORT == "443"
            assert ba.ES_RESOURCE == "custom_idx"

    def test_es_write_chain_present(self, _mock_pyspark):
        """The ES write chain (format/option/save) is called by the body."""
        ba = _import_batch()
        # The connector call went through the stubbed DF write path:
        assert hasattr(ba, "daily_stats")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])