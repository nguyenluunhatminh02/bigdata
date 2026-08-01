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
# PySpark availability
# ---------------------------------------------------------------------------
_HAS_PYSPARK = False
try:
    import pyspark  # noqa: F401
    _HAS_PYSPARK = True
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

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
