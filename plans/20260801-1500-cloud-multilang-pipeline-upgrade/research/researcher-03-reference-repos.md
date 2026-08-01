# Researcher-03: Reference Repo Comparison

Date: 2026-08-01
Scope: Evaluate 2 external GitHub repos as references for the pipeline-upgrade plan.

## Repo 1 — drisskhattabi6/Real-Time-Twitter-Sentiment-Analysis
- Architecture: Kafka producer (CSV) → Spark Streaming (PySpark ML model) → MongoDB → Django dashboard + chart.js/matplotlib.
- Sentiment: **trained PySpark MLLib model** (NOT VADER), trained on twitter_training.csv (74,682 tweets), classes pos/neg/neutral/irrelevant.
- Single-node: `zk-single-kafka-single.yml`.
- `/classify` endpoint for custom text.
- Academic (Master's Big Data, Université Abdelmalek Essaadi).
- Relevance: validates our Kafka→Spark→storage→dashboard pattern. Confirms "trained model in streaming path" as the upgrade direction. Does NOT solve multilingual. MongoDB+Django = regression vs our ES+React+FastAPI.

## Repo 2 — Devazc/Sentiment-Analysis (NoteBooks)
- PySpark classic ML: **Logistic Regression, SVM (linear), Naive Bayes**.
- Feature engineering tested: Hashing TF-IDF vs CountVectorizer TF-IDF, ChiSqSelector, n-grams 1/2/3.
- Dataset: Sentiment140.
- ReadMe mentions an in-progress "ETL Pipeline with Live Sentiment Analysis using pre-trained model, Spark Streaming, Apache Kafka and Docker".
- Relevance: feature-engineering comparison matrix directly informs improving our `ml_train_pipeline.py` (currently only Tokenizer + HashingTF + IDF + LR). No transformers, no multilingual.

## What to borrow
| From | Apply | Plan phase |
|---|---|---|
| Repo 1: trained model in streaming | Strengthen train→eval→serve loop; Spark ML model = cheap English baseline alongside VADER | 2, 3 |
| Repo 2: feature-eng matrix | Upgrade `ml_train_pipeline.py`: CountVectorizer TF-IDF, n-grams, ChiSqSelector, compare LR/SVM/NB | 2, 3 |
| Repo 1: single-node zk/kafka compose | Confirms single-node local dev is standard → Phase 1 direction correct | 1 |
| Both English-only vs our XLM-R/PhoBERT | Confirms our multilingual plan is ahead of these references | 2 |

## What NOT to copy
- MongoDB (ES superior for search/agg)
- Django (React + FastAPI superior)
- VADER-only (replaced by multilingual transformer)
- No fine-tune/eval discipline in either — our plan's eval gate is stronger

## Net assessment
Both repos are reference/comparison material, not adoption targets. Biggest concrete gain: feature-engineering upgrade for `ml_train_pipeline.py` (Phase 2/3) and validation of the model-over-lexicon strategy. Our plan (multilingual XLM-R/PhoBERT + ONNX batch endpoint + eval gates) is ahead of both.
