"""
Spark ML Pipeline – Train a sentiment classifier from HDFS Parquet data.

Uses the accumulated labeled data (POSITIVE/NEGATIVE/NEUTRAL from VADER)
to train a Logistic Regression + TF-IDF pipeline. The trained model is
saved to HDFS for online inference.

Usage:
    spark-submit --master spark://localhost:7077 \\
        src/processing/ml_train_pipeline.py

Environment:
    HDFS_PATH      – Parquet root                (default hdfs://namenode:9000/user/hadoop/reddit_data)
    MODEL_PATH     – HDFS model output path       (default hdfs://namenode:9000/user/hadoop/sentiment_model)
    MIN_SAMPLES    – Minimum samples to train     (default 5000)
"""

import os
import sys
from pyspark.sql import SparkSession
from pyspark.sql.functions import col, length, when, rand
from pyspark.ml.feature import HashingTF, IDF, Tokenizer
from pyspark.ml.classification import LogisticRegression
from pyspark.ml import Pipeline
from pyspark.ml.evaluation import MulticlassClassificationEvaluator

HDFS_PATH   = os.getenv("HDFS_PATH", "hdfs://namenode:9000/user/hadoop/reddit_data")
MODEL_PATH  = os.getenv("MODEL_PATH", "hdfs://namenode:9000/user/hadoop/sentiment_model")
MIN_SAMPLES = int(os.getenv("MIN_SAMPLES", "5000"))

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

# Pipeline: Tokenizer → HashingTF → IDF → Logistic Regression
tokenizer = Tokenizer(inputCol="cleaned_body", outputCol="words")
hashingTF = HashingTF(inputCol="words", outputCol="rawFeatures", numFeatures=10000)
idf = IDF(inputCol="rawFeatures", outputCol="features")
lr = LogisticRegression(maxIter=50, regParam=0.01, elasticNetParam=0.5)

pipeline = Pipeline(stages=[tokenizer, hashingTF, idf, lr])

print("[ML] Training Logistic Regression model …")
model = pipeline.fit(train)

print("[ML] Evaluating …")
predictions = model.transform(test)

evaluator = MulticlassClassificationEvaluator(labelCol="label", predictionCol="prediction", metricName="accuracy")
accuracy = evaluator.evaluate(predictions)
print(f"[ML] Test Accuracy: {accuracy:.4f}")

# Detailed metrics
tp = predictions.filter((col("label") == 1.0) & (col("prediction") == 1.0)).count()
tn = predictions.filter((col("label") == 0.0) & (col("prediction") == 0.0)).count()
fp = predictions.filter((col("label") == 0.0) & (col("prediction") == 1.0)).count()
fn = predictions.filter((col("label") == 1.0) & (col("prediction") == 0.0)).count()
precision = tp / (tp + fp) if (tp + fp) > 0 else 0
recall = tp / (tp + fn) if (tp + fn) > 0 else 0
f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

print(f"[ML] Confusion Matrix:")
print(f"      TP={tp}  FP={fp}")
print(f"      FN={fn}  TN={tn}")
print(f"      Precision={precision:.4f}  Recall={recall:.4f}  F1={f1:.4f}")

# Save model to HDFS
print(f"[ML] Saving model to {MODEL_PATH} …")
model.write().overwrite().save(MODEL_PATH)
print(f"[ML] Model saved successfully")

# Also save pipeline for inference
pipeline_path = MODEL_PATH.replace("sentiment_model", "sentiment_pipeline")
pipeline.write().overwrite().save(pipeline_path)
print(f"[ML] Pipeline saved to {pipeline_path}")

print(f"[ML] Training complete!")
spark.stop()
