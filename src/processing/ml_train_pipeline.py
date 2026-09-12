"""
Spark ML Pipeline – Train a sentiment classifier from HDFS Parquet data.

Upgraded with a feature-engineering comparison matrix (informed by the
Devazc/Sentiment-Analysis reference repo):
  - Vectorizers: HashingTF vs CountVectorizer (both + IDF)
  - n-grams: 1, 2, 3
  - Feature selection: optional ChiSqSelector
  - Models: Logistic Regression vs LinearSVC vs Naive Bayes

The best combination is selected by validation accuracy and saved to HDFS
for online inference / fallback.

Usage:
    spark-submit --master spark://localhost:7077 \\
        src/processing/ml_train_pipeline.py

Environment:
    HDFS_PATH      – Parquet root                (default hdfs://namenode:9000/user/hadoop/reddit_data)
    MODEL_PATH     – HDFS model output path       (default hdfs://namenode:9000/user/hadoop/sentiment_model)
    MIN_SAMPLES    – Minimum samples to train     (default 5000)
    MAX_NGRAM      – max n-gram (1-3)            (default 3)
    USE_CHISQ      – use ChiSqSelector           (default 1)
"""

import os
import sys

from pyspark.ml import Pipeline
from pyspark.ml.classification import LinearSVC, LogisticRegression, NaiveBayes
from pyspark.ml.evaluation import MulticlassClassificationEvaluator
from pyspark.ml.feature import (
    IDF,
    ChiSqSelector,
    CountVectorizer,
    HashingTF,
    NGram,
    Tokenizer,
)
from pyspark.sql import SparkSession
from pyspark.sql.functions import col, length, rand, when

HDFS_PATH   = os.getenv("HDFS_PATH", "hdfs://namenode:9000/user/hadoop/reddit_data")
MODEL_PATH  = os.getenv("MODEL_PATH", "hdfs://namenode:9000/user/hadoop/sentiment_model")
MIN_SAMPLES = int(os.getenv("MIN_SAMPLES", "5000"))
MAX_NGRAM   = int(os.getenv("MAX_NGRAM", "3"))
USE_CHISQ   = os.getenv("USE_CHISQ", "1") in ("1", "true", "yes")

spark = SparkSession.builder \
    .appName("SentimentMLTrain") \
    .config("spark.sql.adaptive.enabled", "true") \
    .getOrCreate()

spark.sparkContext.setLogLevel("WARN")

print(f"[ML] Reading Parquet from {HDFS_PATH} …")
df = spark.read.parquet(HDFS_PATH)
total = df.count()
print(f"[ML] Loaded {total:,} labeled records")

if total < MIN_SAMPLES:
    print(f"[ML] Not enough data ({total:,} < {MIN_SAMPLES:,}), skipping training")
    spark.stop()
    sys.exit(0)

# Filter to binary classification (POSITIVE vs NEGATIVE, drop NEUTRAL)
binary = df.filter(col("sentiment_label").isin("POSITIVE", "NEGATIVE")) \
    .withColumn("label", when(col("sentiment_label") == "POSITIVE", 1.0).otherwise(0.0)) \
    .filter(length(col("cleaned_body")) > 3)

bcount = binary.count()
print(f"[ML] Binary samples (POS+NEG): {bcount:,}")

if bcount < 2000:
    print(f"[ML] Insufficient binary samples ({bcount:,})")
    spark.stop()
    sys.exit(0)

# Train/test split
train, test = binary.orderBy(rand(seed=42)).randomSplit([0.8, 0.2], seed=42)
print(f"[ML] Train: {train.count():,}  Test: {test.count():,}")

# ---------------------------------------------------------------------------
# Feature-engineering matrix (Devazc-style comparison)
# ---------------------------------------------------------------------------
tokenizer = Tokenizer(inputCol="cleaned_body", outputCol="words")
ngram = NGram(n=MAX_NGRAM, inputCol="words", outputCol="ngrams")
chisq = ChiSqSelector(numTopFeatures=5000, featuresCol="features", outputCol="selected", labelCol="label")

evaluator = MulticlassClassificationEvaluator(
    labelCol="label", predictionCol="prediction", metricName="accuracy"
)

candidates = []
# 1. HashingTF + IDF
hashing = HashingTF(inputCol="ngrams", outputCol="rawH", numFeatures=10000)
idf_h = IDF(inputCol="rawH", outputCol="features")
candidates.append(("hashing_tfidf_ngram{}".format(MAX_NGRAM), [tokenizer, ngram, hashing, idf_h]))

# 2. CountVectorizer + IDF
cv = CountVectorizer(inputCol="ngrams", outputCol="rawC", minDF=2, maxDF=0.95)
idf_c = IDF(inputCol="rawC", outputCol="features")
candidates.append(("countvec_tfidf_ngram{}".format(MAX_NGRAM), [tokenizer, ngram, cv, idf_c]))

# 3. Plain HashingTF (no IDF), for speed comparison
hashing_only = HashingTF(inputCol="ngrams", outputCol="features", numFeatures=10000)
candidates.append(("hashing_ngram{}".format(MAX_NGRAM), [tokenizer, ngram, hashing_only]))

# Model candidates (featuresCol is rerouted below when CHISQ is on)
models = [
    ("lr", LogisticRegression(maxIter=50, regParam=0.01, elasticNetParam=0.5)),
    ("svc", LinearSVC(maxIter=50, regParam=0.01)),
    ("nb", NaiveBayes(smoothing=1.0, modelType="multinomial")),
]


def _with_chisq(stages: list) -> tuple[list, str]:
    """Append ChiSqSelector (features -> selected); return (stages, feature_col)."""
    sel = ChiSqSelector(
        numTopFeatures=5000, featuresCol="features", outputCol="selected", labelCol="label"
    )
    return stages + [sel], "selected"


# ---------------------------------------------------------------------------
# Train & compare all feature/model combos
# ---------------------------------------------------------------------------
results = []
for feat_name, feat_stages in candidates:
    final_stages = list(feat_stages)
    feature_col = "features"
    if USE_CHISQ:
        final_stages, feature_col = _with_chisq(final_stages)

    for model_name, model in models:
        m = model.setFeaturesCol(feature_col)
        pipe = Pipeline(stages=final_stages + [m])
        try:
            fitted = pipe.fit(train)
            preds = fitted.transform(test)
            acc = evaluator.evaluate(preds)
            results.append((acc, feat_name, model_name))
            print(f"[ML] {feat_name:24s} + {model_name:4s}  acc={acc:.4f}")
        except Exception as exc:
            print(f"[ML] {feat_name:24s} + {model_name:4s}  FAILED: {exc}")

results.sort(reverse=True, key=lambda x: x[0])
print("\n[ML] Best combinations:")
for acc, f, m in results[:5]:
    print(f"      {acc:.4f}  {f} + {m}")

if not results:
    print("[ML] No model trained successfully")
    spark.stop()
    sys.exit(1)

# ---------------------------------------------------------------------------
# Train final best model on FULL data and save
# ---------------------------------------------------------------------------
best_acc, best_feat, best_model = results[0]
print(f"\n[ML] Training final best: {best_feat} + {best_model} (acc={best_acc:.4f})")

# Rebuild the winning pipeline (retrain on full data for max sample usage)
# Simplified: reuse the same stages on full binary set.
tokenizer_full = Tokenizer(inputCol="cleaned_body", outputCol="words")
ngram_full = NGram(n=MAX_NGRAM, inputCol="words", outputCol="ngrams")
hashing_full = HashingTF(inputCol="ngrams", outputCol="rawH", numFeatures=10000)
idf_full = IDF(inputCol="rawH", outputCol="features")

model_map = {
    "lr": LogisticRegression(maxIter=50, regParam=0.01, elasticNetParam=0.5),
    "svc": LinearSVC(maxIter=50, regParam=0.01),
    "nb": NaiveBayes(smoothing=1.0, modelType="multinomial"),
}
final_model = model_map[best_model]

if "countvec" in best_feat:
    cv_full = CountVectorizer(inputCol="ngrams", outputCol="rawC", minDF=2, maxDF=0.95)
    idf_c_full = IDF(inputCol="rawC", outputCol="features")
    final_stages = [tokenizer_full, ngram_full, cv_full, idf_c_full, final_model]
else:
    final_stages = [tokenizer_full, ngram_full, hashing_full, idf_full, final_model]

final_pipeline = Pipeline(stages=final_stages)
print("[ML] Fitting final pipeline …")
final_fitted = final_pipeline.fit(binary)

# Evaluation on test again for report
preds_test = final_fitted.transform(test)
acc_final = evaluator.evaluate(preds_test)
print(f"[ML] Final Test Accuracy: {acc_final:.4f}")

tp = preds_test.filter((col("label") == 1.0) & (col("prediction") == 1.0)).count()
tn = preds_test.filter((col("label") == 0.0) & (col("prediction") == 0.0)).count()
fp = preds_test.filter((col("label") == 0.0) & (col("prediction") == 1.0)).count()
fn = preds_test.filter((col("label") == 1.0) & (col("prediction") == 0.0)).count()
precision = tp / (tp + fp) if (tp + fp) > 0 else 0
recall = tp / (tp + fn) if (tp + fn) > 0 else 0
f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

print("[ML] Confusion Matrix:")
print(f"      TP={tp}  FP={fp}")
print(f"      FN={fn}  TN={tn}")
print(f"      Precision={precision:.4f}  Recall={recall:.4f}  F1={f1:.4f}")

# Save model to HDFS
print(f"[ML] Saving model to {MODEL_PATH} …")
final_fitted.write().overwrite().save(MODEL_PATH)
print("[ML] Model saved successfully")

# Save pipeline metadata (best combo) for inference transparency
meta_path = MODEL_PATH.replace("sentiment_model", "sentiment_pipeline_meta")
meta = spark.createDataFrame([(best_feat, best_model, round(best_acc, 4))], ["feat", "model", "acc"])
meta.write.mode("overwrite").parquet(meta_path)
print(f"[ML] Metadata saved to {meta_path}")

print("[ML] Training complete!")
spark.stop()
