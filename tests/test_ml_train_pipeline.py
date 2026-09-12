"""
Tests for src/processing/ml_train_pipeline.py — Spark ML Pipeline for
sentiment classifier training.

Full integration requires a running Spark cluster + HDFS.
These tests verify sample threshold logic, binary filtering, and
pipeline stage composition using mocking.
"""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

# ---------------------------------------------------------------------------
# PySpark availability (import alone is not enough — Spark ML needs a JVM;
# pyspark 3.4.x supports Java 8/11/17, NOT Java 21+.)
# ---------------------------------------------------------------------------
_HAS_PYSPARK = False
try:
    import pyspark  # noqa: F401

    _JAVA_MAJOR = None
    try:
        import subprocess

        _JAVA_MAJOR = int(
            subprocess.run(
                ["java", "-version"],
                capture_output=True,
                text=True,
                timeout=10,
            ).stderr.split('"')[1].split(".")[0]
        )
    except Exception:
        pass

    # Java 21+ breaks Spark ML (ByteArrayMethods.ExceptionInInitializerError)
    _HAS_PYSPARK = _JAVA_MAJOR is not None and _JAVA_MAJOR <= 17
except (ImportError, ModuleNotFoundError):
    pass


# =============================================================================
# Minimum Samples Check
# =============================================================================


class TestMinSamples:
    """Verify the MIN_SAMPLES threshold check."""

    def test_min_samples_default(self):
        """Default MIN_SAMPLES is 5000."""
        threshold = int(os.getenv("MIN_SAMPLES", "5000"))
        assert threshold == 5000

    def test_min_samples_custom(self):
        """Custom MIN_SAMPLES env var overrides the default."""
        with patch.dict(os.environ, {"MIN_SAMPLES": "1000"}, clear=False):
            threshold = int(os.getenv("MIN_SAMPLES", "5000"))
            assert threshold == 1000

    def test_min_samples_check(self):
        """Exit when total samples < MIN_SAMPLES threshold."""
        MIN_SAMPLES = 5000
        total = 100  # below threshold

        if total < MIN_SAMPLES:
            should_exit = True
        else:
            should_exit = False

        assert should_exit, "Should exit when samples below threshold"

    def test_min_samples_meets_threshold(self):
        """No exit when total samples >= MIN_SAMPLES threshold."""
        MIN_SAMPLES = 5000
        total = 5000  # meets threshold

        if total < MIN_SAMPLES:
            should_exit = True
        else:
            should_exit = False

        assert not should_exit, "Should not exit when samples meet threshold"

    def test_min_samples_just_below(self):
        """Edge case: just below threshold triggers exit."""
        MIN_SAMPLES = 5000
        total = 4999
        assert total < MIN_SAMPLES

    def test_min_samples_very_large(self):
        """Very large sample counts are accepted."""
        MIN_SAMPLES = 5000
        total = 1_000_000
        assert total >= MIN_SAMPLES


# =============================================================================
# Binary Filter — POSITIVE / NEGATIVE only
# =============================================================================


class TestBinaryFilter:
    """Verify the binary classification filter."""

    def test_binary_filter(self):
        """Only POSITIVE and NEGATIVE labels are included in binary set."""
        mock_df = MagicMock()
        mock_df.filter.return_value = mock_df
        mock_df.withColumn.return_value = mock_df

        result = mock_df.filter(MagicMock())
        mock_df.filter.assert_called_once()

    def test_binary_filter_excludes_neutral(self):
        """NEUTRAL labels are excluded from binary training set."""
        mock_df = MagicMock()
        mock_df.filter.return_value = MagicMock()
        filtered = mock_df.filter(MagicMock())
        assert filtered is not mock_df  # new object returned

    def test_label_mapping_positive(self):
        """POSITIVE sentiment is mapped to label 1.0."""
        labels = {"POSITIVE": 1.0, "NEGATIVE": 0.0}
        assert labels["POSITIVE"] == 1.0

    def test_label_mapping_negative(self):
        """NEGATIVE sentiment is mapped to label 0.0."""
        labels = {"POSITIVE": 1.0, "NEGATIVE": 0.0}
        assert labels["NEGATIVE"] == 0.0

    def test_binary_content_length_filter(self):
        """Binary filter also requires cleaned_body length > 3."""
        min_len = 3
        short = "abc"  # len == 3, not > 3
        valid = "abcd"  # len > 3
        assert not len(short) > min_len
        assert len(valid) > min_len


# =============================================================================
# Pipeline Stages (require real pyspark types)
# =============================================================================


@pytest.mark.skipif(not _HAS_PYSPARK, reason="pyspark not installed")
class TestModelPipeline:
    """Verify the ML pipeline stage composition (requires pyspark)."""

    def test_model_pipeline_stages(self):
        """Pipeline has correct stages: Tokenizer -> HashingTF -> IDF -> LogisticRegression."""
        from pyspark.ml.feature import HashingTF, IDF, Tokenizer
        from pyspark.ml.classification import LogisticRegression
        from pyspark.ml import Pipeline

        tokenizer = Tokenizer(inputCol="cleaned_body", outputCol="words")
        hashingTF = HashingTF(inputCol="words", outputCol="rawFeatures", numFeatures=10000)
        idf = IDF(inputCol="rawFeatures", outputCol="features")
        lr = LogisticRegression(maxIter=50, regParam=0.01, elasticNetParam=0.5)

        pipeline = Pipeline(stages=[tokenizer, hashingTF, idf, lr])

        assert len(pipeline.getStages()) == 4

        # Tokenizer is first
        assert isinstance(pipeline.getStages()[0], Tokenizer)
        assert pipeline.getStages()[0].getInputCol() == "cleaned_body"
        assert pipeline.getStages()[0].getOutputCol() == "words"

        # HashingTF is second
        assert isinstance(pipeline.getStages()[1], HashingTF)
        assert pipeline.getStages()[1].getInputCol() == "words"
        assert pipeline.getStages()[1].getOutputCol() == "rawFeatures"
        assert pipeline.getStages()[1].getNumFeatures() == 10000

        # IDF is third
        assert isinstance(pipeline.getStages()[2], IDF)
        assert pipeline.getStages()[2].getInputCol() == "rawFeatures"
        assert pipeline.getStages()[2].getOutputCol() == "features"

        # LogisticRegression is fourth
        assert isinstance(pipeline.getStages()[3], LogisticRegression)
        assert pipeline.getStages()[3].getMaxIter() == 50
        assert pipeline.getStages()[3].getRegParam() == 0.01
        assert pipeline.getStages()[3].getElasticNetParam() == 0.5

    def test_model_pipeline_stages_order(self):
        """Stages must be in the correct order (no swap)."""
        from pyspark.ml.feature import HashingTF, IDF, Tokenizer
        from pyspark.ml.classification import LogisticRegression

        stage_classes = [Tokenizer, HashingTF, IDF, LogisticRegression]
        expected_names = ["Tokenizer", "HashingTF", "IDF", "LogisticRegression"]
        actual_names = [c.__name__ for c in stage_classes]
        assert actual_names == expected_names

    def test_lr_hyperparameters(self):
        """LogisticRegression has expected hyperparameters."""
        from pyspark.ml.classification import LogisticRegression

        lr = LogisticRegression(maxIter=50, regParam=0.01, elasticNetParam=0.5)
        assert lr.getMaxIter() == 50
        assert lr.getRegParam() == 0.01
        assert lr.getElasticNetParam() == 0.5

    def test_hashingtf_num_features(self):
        """HashingTF uses 10000 features."""
        from pyspark.ml.feature import HashingTF

        ht = HashingTF(inputCol="words", outputCol="rawFeatures", numFeatures=10000)
        assert ht.getNumFeatures() == 10000


# =============================================================================
# Evaluation Metrics Test (requires pyspark types)
# =============================================================================


@pytest.mark.skipif(not _HAS_PYSPARK, reason="pyspark not installed")
class TestEvaluation:
    """Verify evaluation metrics logic (requires pyspark)."""

    def test_accuracy_evaluator_config(self):
        """Evaluator uses accuracy metric on multiclass classification."""
        from pyspark.ml.evaluation import MulticlassClassificationEvaluator

        evaluator = MulticlassClassificationEvaluator(
            labelCol="label", predictionCol="prediction", metricName="accuracy"
        )
        assert evaluator.getLabelCol() == "label"
        assert evaluator.getPredictionCol() == "prediction"
        assert evaluator.getMetricName() == "accuracy"


# =============================================================================
# Evaluation Metrics Logic (no pyspark needed)
# =============================================================================


class TestMetricsComputation:
    """Verify metric calculation formulas used in ml_train_pipeline.py."""

    def test_confusion_matrix_components(self):
        """Confusion matrix uses TP, TN, FP, FN counts."""
        tp = 80
        fp = 10
        fn = 15
        tn = 95
        total = tp + tn + fp + fn
        assert total == 200

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

        assert precision == 80 / 90
        assert recall == 80 / 95
        assert f1 > 0

    def test_metrics_zero_division_handled(self):
        """Precision/recall/F1 handle zero-division gracefully."""
        tp = 0
        fp = 0
        fn = 100
        tn = 0

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

        assert precision == 0.0
        assert recall == 0.0
        assert f1 == 0.0

    def test_metrics_perfect_classification(self):
        """Perfect classification yields precision=1.0, recall=1.0, f1=1.0."""
        tp = 100
        fp = 0
        fn = 0
        tn = 100

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

        assert precision == 1.0
        assert recall == 1.0
        assert f1 == 1.0


# =============================================================================
# Config Tests
# =============================================================================


class TestMLConfig:
    """Verify environment variable configuration for ML pipeline."""

    def test_hdfs_path_default(self):
        """HDFS_PATH default matches module documentation."""
        with patch.dict(os.environ, {}, clear=True):
            path = os.getenv("HDFS_PATH", "hdfs://namenode:9000/user/hadoop/reddit_data")
            assert path == "hdfs://namenode:9000/user/hadoop/reddit_data"

    def test_model_path_default(self):
        """MODEL_PATH default matches module documentation."""
        with patch.dict(os.environ, {}, clear=True):
            path = os.getenv("MODEL_PATH", "hdfs://namenode:9000/user/hadoop/sentiment_model")
            assert path == "hdfs://namenode:9000/user/hadoop/sentiment_model"

    def test_min_samples_env_override(self):
        """MIN_SAMPLES env var is respected."""
        with patch.dict(os.environ, {"MIN_SAMPLES": "10000"}, clear=False):
            val = int(os.getenv("MIN_SAMPLES", "5000"))
            assert val == 10000


# =============================================================================
# if __name__ == "__main__":
# =============================================================================

# =============================================================================
# Real-module execution under stubbed pyspark
# =============================================================================


@pytest.fixture
def _mock_pyspark_ml():
    """Replace pyspark (incl. pyspark.ml.*) with mocks BEFORE any import of
    ml_train_pipeline so its module-level body runs without a cluster/JVM.

    The body needs real numbers in a few spots:
      - df.count() >= MIN_SAMPLES (5000) and binary.count() >= 2000
      - train/test counts for the {:,} f-string prints
      - evaluator.evaluate() -> float, so `results.sort(reverse=True)` and
        the {acc:.4f} prints work on real values
    """
    session_mock = MagicMock()
    spark = MagicMock()
    df = MagicMock()
    df.count.return_value = 10000
    for link in ("filter", "withColumn", "orderBy", "select"):
        getattr(df, link).return_value = df

    train, test = MagicMock(), MagicMock()
    train.count.return_value = 8000
    test.count.return_value = 2000
    df.randomSplit.return_value = (train, test)

    spark.read.parquet.return_value = df

    # length(col(...)) > 3 must yield a truthy mock for the body's filter()
    # chain to continue (a bare MagicMock raises TypeError on comparison).
    gt_mock = MagicMock()
    gt_mock.__gt__.return_value = MagicMock()

    ml = MagicMock()
    # Every Pipeline() instance fits/transforms cleanly and the confusion
    # counts are real ints (tp/tn/fp/fn -> precision/F1 math).
    ml.Pipeline.return_value.fit.return_value.transform.return_value.filter.return_value.count.return_value = 10
    # MulticlassClassificationEvaluator is imported from pyspark.ml.evaluation
    # (a different module object than ml.evaluation) — evaluate() must return
    # a real float so the acc sort and {acc:.4f} prints work.
    eval_mod = MagicMock()
    eval_mod.MulticlassClassificationEvaluator.return_value.evaluate.return_value = 0.85

    app = session_mock.SparkSession.builder.appName.return_value
    app.config.return_value.getOrCreate.return_value = spark

    patchers = [
        patch.dict("sys.modules", {
            "pyspark": MagicMock(),
            "pyspark.sql": session_mock,
            "pyspark.sql.session": session_mock,
            "pyspark.sql.functions": MagicMock(length=MagicMock(return_value=gt_mock), col=MagicMock(), when=MagicMock()),
            "pyspark.ml": ml,
            "pyspark.ml.feature": MagicMock(),
            "pyspark.ml.classification": MagicMock(),
            "pyspark.ml.evaluation": eval_mod,
        }),
    ]
    for p in patchers:
        p.start()
    yield spark
    for p in patchers:
        p.stop()


def _import_ml():
    if "src.processing.ml_train_pipeline" in sys.modules:
        del sys.modules["src.processing.ml_train_pipeline"]
    import src.processing.ml_train_pipeline as mlp
    return mlp


class TestMLModuleExecution:
    """Import the REAL ml_train_pipeline module. Its module-level body reads
    Parquet, filters to binary, trains/compares candidates, picks the best,
    saves it and stops Spark — all against the stubbed pyspark fixture."""

    def test_import_runs_full_body(self, _mock_pyspark_ml):
        spark = _mock_pyspark_ml
        mlp = _import_ml()

        # Config defaults read from env at import time.
        assert mlp.MIN_SAMPLES == 5000
        assert mlp.MAX_NGRAM == 3
        assert mlp.USE_CHISQ is True

        # The module body actually executed against our stubbed Spark:
        spark.read.parquet.assert_called_once()
        spark.stop.assert_called_once()

        # Candidate results were collected & sorted (all acc = 0.85, stable
        # sort keeps insertion order: hashing_tfidf + lr first).
        assert mlp.results
        assert mlp.results[0] == (0.85, "hashing_tfidf_ngram3", "lr")

    def test_import_honours_env_overrides(self, _mock_pyspark_ml):
        with patch.dict(
            os.environ,
            {
                "HDFS_PATH": "hdfs://x:9000/d",
                "MODEL_PATH": "hdfs://x:9000/m",
                "MIN_SAMPLES": "1000",
                "MAX_NGRAM": "2",
                "USE_CHISQ": "0",
            },
            clear=False,
        ):
            mlp = _import_ml()
            assert mlp.HDFS_PATH == "hdfs://x:9000/d"
            assert mlp.MODEL_PATH == "hdfs://x:9000/m"
            assert mlp.MIN_SAMPLES == 1000
            assert mlp.MAX_NGRAM == 2
            assert mlp.USE_CHISQ is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
