# Phase 2: Multi-language NLP Service (Vietnamese + English)

## Context Links
- `research\researcher-01-nlp-multilang.md` (model comparison, ONNX, dynamic batching)
- `research\researcher-03-reference-repos.md` (Devazc feature-eng matrix → ML baseline upgrade)
- `c:\Users\Lenovo\Desktop\bigdata\nlp\sentiment_service.py` (current VADER-only FastAPI service)
- `c:\Users\Lenovo\Desktop\bigdata\src\processing\ml_train_pipeline.py` (current LR+TF-IDF Spark trainer)

## Overview
- Date: 2026-08-01 | Priority: HIGH | Status: PLANNED
- Purpose: Make the FastAPI NLP microservice produce real Vietnamese + English sentiment. Today VADER scores Vietnamese ~0 (RSS producers ingest 14 VN feeds).

## Key Insights
- Model decision (DECISION GATE — see Unresolved): **XLM-RoBERTa-base (MIT, 270M)** recommended over PhoBERT-base-v2 (AGPL-3.0, legal risk). XLM-R needs NO word segmentation (BPE on raw text) → drops VnCoreNLP dependency entirely. Cost: ~1-3 accuracy pts vs PhoBERT on VN.
- Deploy as **external batch inference endpoint** (NOT in-process Spark UDF): one warm model, versionable, GIL-safe, shared across executors.
- **ONNX Runtime int8 + dynamic batching** is the throughput lever: 17-167 msg/s is modest → single 4-8 vCPU node is plenty.
- **Fallback chain** (hybrid resilience): primary XLM-R; if service/endpoint down → VADER for EN, underthesea for VN (never route VN→VADER silently).
- **Language routing**: fastText `lid.176` OR diacritic heuristic → set `language` field (VN/EN) used by Spark fallback + dashboards.
- Fine-tune on own labeled data (~1-2K samples) to beat community checkpoints; evaluate on UIT-ViSD / UIT-ViSFD.
- **ML baseline (from reference repos)**: keep a *cheap English baseline* for cost/speed comparisons — Devazc's feature-eng matrix (CountVectorizer TF-IDF vs Hashing, n-grams 1-3, ChiSqSelector; LR/SVM/NB) directly upgrades `ml_train_pipeline.py`. This LR+TF-IDF model = fast English fallback AND a benchmark to prove XLM-R value. Ref: `researcher-03-reference-repos.md`.

## Requirements
1. Model: XLM-RoBERTa-base fine-tuned on VN + EN sentiment, exported to ONNX int8.
2. Endpoint `POST /batch_predict` with real dynamic batching (20-50ms window / max batch) + LRU cache.
3. `POST /predict` preserved for single-shot (chatbot etc.).
4. Language detection → `language` field in response.
5. Fallback: VADER (EN) / underthesea (VN) when model unavailable — with a circuit breaker.
6. Prometheus metrics: per-language latency, batch size, fallback rate.
7. Model artifacts versioned + downloaded on build (NOT committed to git).

## Architecture
```
[Spark mapPartitions] ──HTTP batch──▶ [FastAPI /batch_predict]
                                          ├─ language router (fastText lid.176)
                                          ├─ ONNX Runtime int8 XLM-R (dynamic batching)
                                          ├─ LRU cache (normalized-text key)
                                          └─ fallback: VADER (EN) / underthesea (VN)
Model pipeline: HF checkpoint → fine-tune (own data) → optimum/onnx int8 → nlp/models/
```
- `nlp/sentiment_service.py` stays the FastAPI entrypoint; model code moves to new modules.
- Deployment: same container (`docker/Dockerfile.sentiment`) now with model files baked in via build arg, or mounted volume.

## Related Code Files
### Modify
- `c:\Users\Lenovo\Desktop\bigdata\nlp\sentiment_service.py` — delegate to model/preprocess modules; add `/batch_predict` (real batching), language field, fallback wiring, updated Prometheus metrics.
- `c:\Users\Lenovo\Desktop\bigdata\docker\Dockerfile.sentiment` — add onnxruntime, transformers/tokenizers (or optimum), underthesea, fasttext-wheel or fallback; copy `nlp/` and model dir.
- `c:\Users\Lenovo\Desktop\bigdata\requirements.txt` — add onnxruntime, transformers, tokenizers, underthesea, fasttext (or create `nlp/requirements.txt`).
- `c:\Users\Lenovo\Desktop\bigdata\tests\test_nlp_service.py` — add VN + EN cases, batching, fallback, language field.

### Create
- `c:\Users\Lenovo\Desktop\bigdata\nlp\preprocess.py` — shared Unicode-safe cleaning (normalize diacritics, lowercase, strip URLs/mentions/emoji map) — THE canonical cleaning used by Spark in Phase 3 (DRY).
- `c:\Users\Lenovo\Desktop\bigdata\nlp\model_loader.py` — singleton ONNX session + tokenizer + LRU cache + dynamic batch queue.
- `c:\Users\Lenovo\Desktop\bigdata\nlp\language_router.py` — fastText lid.176 wrapper + diacritic heuristic fallback.
- `c:\Users\Lenovo\Desktop\bigdata\nlp\fallback.py` — VADER + underthesea adapters returning same schema.
- `c:\Users\Lenovo\Desktop\bigdata\scripts\export_onnx.py` — fine-tune checkpoint → optimum ONNX export → int8 dynamic quant → `nlp/models/`.
- `c:\Users\Lenovo\Desktop\bigdata\nlp\finetune\train_sentiment.py` — fine-tune XLM-R on VN (UIT-ViSD/ViSFD) + EN (sentiment140 subset); saves HF checkpoint.
- `c:\Users\Lenovo\Desktop\bigdata\nlp\finetune\evaluate.py` — eval on held-out sets; prints per-language F1/acc.
- `c:\Users\Lenovo\Desktop\bigdata\nlp\models\.gitkeep` + `nlp\models\README.md` — document artifact provenance + license.

### Delete
- None.

## Implementation Steps
1. **Model decision gate** (blocker): confirm XLM-R (MIT) vs PhoBERT (AGPL). Default = XLM-R. Document in `nlp\models\README.md`.
2. Scaffold `nlp/preprocess.py`: move cleaning logic from `sentiment_service.py`; make Unicode-safe (do NOT strip Vietnamese diacritics); add emoji map + URL/mention regex; unit-test.
3. Build `nlp/language_router.py`: try fastText `lid.176` (download ~1MB .bin on build); fallback = Vietnamese diacritic heuristic (presence of ơ/ư/đ/ă...). Return `VN|EN|OTHER`.
4. Build `nlp/model_loader.py`: ONNX session (int8), `AutoTokenizer`, LRU cache keyed by normalized text, dynamic batching via asyncio queue (max_batch_time=30ms or max_size=128).
5. Build `nlp/fallback.py`: `vader_sentiment(text)` → (compound,label); `underthesea_sentiment(text)` → same shape (VN lexicon).
6. Rewrite `nlp/sentiment_service.py`: `/predict` and `/batch_predict` call `model_loader`; on `ModelUnavailableError` → route by language → fallback; add metrics `nlp_language_total{lang}`, `nlp_batch_size_histogram`, `nlp_fallback_total{reason}`.
7. Fine-tune: `nlp/finetune/train_sentiment.py` on VN (1-2K labeled) + EN (5K subset of sentiment140); 3 labels POS/NEG/NEU; save to `nlp/models/finetuned/`.
8. Export: `scripts/export_onnx.py` → `optimum-cli export onnx` → quantize int8 dynamic → `nlp/models/xlmr-int8.onnx`.
9. Update `docker/Dockerfile.sentiment` + `requirements.txt`; test `docker build`.
10. Upgrade `ml_train_pipeline.py` to the Devazc feature-eng matrix (Ref `researcher-03`): try CountVectorizer TF-IDF, n-grams (1,2,3), ChiSqSelector; compare LR vs SVM(linear) vs NaiveBayes on English sentiment140 subset. Save best as `nlp/models/ml-baseline/` for fallback + XLM-R benchmark.
11. Update/extend tests; run pytest.

## Todo list
- [ ] Model decision gate resolved + documented
- [ ] `nlp/preprocess.py` (Unicode-safe) + tests
- [ ] `nlp/language_router.py` (fastText + heuristic)
- [ ] `nlp/model_loader.py` (ONNX int8 + dynamic batching + LRU)
- [ ] `nlp/fallback.py` (VADER EN / underthesea VN)
- [ ] Rewrite `sentiment_service.py` (`/predict`, `/batch_predict`, language, metrics)
- [ ] Fine-tune + evaluate (VN & EN F1 in README)
- [ ] `scripts/export_onnx.py` produces `nlp/models/xlmr-int8.onnx`
- [ ] Dockerfile.sentiment + requirements updated; container builds
- [ ] `ml_train_pipeline.py` feature-eng matrix (CountVec TF-IDF, n-grams, ChiSq; LR/SVM/NB) — best model saved
- [ ] pytest green incl. new VN/EN/fallback tests

## Success Criteria
- `POST /batch_predict` on Vietnamese text (e.g. "sản phẩm này quá tệ") returns a non-zero, correct label.
- EN still works (VADER-parity or better via XLM-R).
- 10K msg/min equivalent batch workload completes on 4-8 vCPU with p95 < 1s per batch.
- Fallback triggers when model file is missing; metrics reflect fallback count.
- Language field VN/EN correct on a 100-sample mixed corpus (≥90% agreement).

## Risk Assessment
- AGPL-3.0 PhoBERT → mitigation: XLM-R (MIT). If VN accuracy insufficient, legal review before PhoBERT.
- ONNX int8 accuracy drop (~1-2 pts) → evaluate; keep fp16 as fallback option.
- fastText wheel availability on container arch → heuristic fallback always available.
- underthesea is weak but better than VADER for VN — only a fallback, not primary.
- Community fine-tunes unvalidated → we fine-tune on our own data.

## Security Considerations
- Model artifacts from HF hub: pin revision hashes; no secrets in `nlp/models/`.
- `/batch_predict` should bound request size (max texts) to prevent memory abuse; add auth gate in Phase 6.
- No logging of raw body text at DEBUG (PII/social content) — redact in logs.

## Next Steps
- Phase 3: wire this service into Spark `mapPartitions`.
