# Researcher-01: Multi-language NLP (Vietnamese + English) for Spark Streaming

Date: 2026-08-01
Scope: Vietnamese+English sentiment, 1-10K msg/min, cloud, production.

## 1. Vietnamese sentiment models

- **`vinai/phobert-base-v2`** (RECOMMENDED base): RoBERTa arch, 135M params, seq 256, pretrained 20GB Wiki/News + 120GB OSCAR.
  - **License: AGPL-3.0 (verified on model card)** — compliance risk for proprietary deployment; legal review needed.
  - **Requires word segmentation** before encoding (VnCoreNLP RDRSegmenter / `py_vncorenlp`, tone normalization). Skipping degrades accuracy significantly.
  - Beats multilingual models on VN POS/NER/dep parsing/NLI (EMNLP 2020).
  - Sources: https://huggingface.co/vinai/phobert-base-v2 ; https://arxiv.org/abs/2003.00744
- `vinai/phobert-base` (original): license commonly cited MIT but **unverified** — confirm before use.
- Fine-tuned sentiment checkpoints (community, must eval): `i2lsh/phobert-sentiment-analysis`, `tuner07/vietnamese-sentiment-analysis`, `kyleinviet/ultra-base-phobert-finetuned-vi-sentiment`, `jane123456789/phobert-sentiment`. Labels pos/neu/neg. Datasets: UIT-ViSD / UIT-ViSFD. Expect ~80-87% acc/F1 for good fine-tunes — validate on own labeled corpus.
- **underthesea** (MIT): lexicon/VADER-like VN baseline; cheap fallback, NOT transformer-grade. https://github.com/undertheseanlp/underthesea

## 2. Multilingual vs PhoBERT

| Model | Params | License | VN accuracy | Notes |
|---|---|---|---|---|
| phobert-base-v2 | 135M | AGPL-3.0 | best VN | needs word seg |
| xlm-roberta-base | 270M | MIT | −1..−3pts vs PhoBERT | single model 100 langs |
| xlm-roberta-large | 550M | MIT | ~PhoBERT | 4x compute, heavy CPU |
| distilbert-base-multilingual-cased | ~134M | Apache-2.0 | notably lower | smallest/fastest |
| LaBSE | 471M | MIT | n/a (embedding) | retrieval not sentiment |

Trade-off: VN-only → PhoBERT wins (half size of XLM-R base). Multi-lang single model + MIT license → XLM-R. Sources: https://huggingface.co/xlm-roberta-base ; https://arxiv.org/abs/1911.02116

## 3. Deployment in Spark — EXTERNAL INFERENCE SERVICE (recommended)

Throughput 1-10K msg/min = **17-167 msg/s** — modest.

- **Option A — separate batch endpoint service (RECOMMENDED):** extend existing FastAPI with `/batch_predict`; Spark `mapPartitions` sends batches (50-500 texts) via pooled client; dynamic batching inside service.
  - Pros: scales independently; GPU later; model versioning/restart without disturbing streaming; one warm model shared (no 135M × N executors); GIL isolated; cache shared.
  - Cons: one network hop (1-5ms local); needs backpressure + pool.
- **Option B — in-process ONNX in pandas UDF:** no network, but ~540MB fp32/executor, cold-start per driver restart, ONNX/Spark JNI coupling, awkward GPU. At 17-167 msg/s buys nothing.
- **Recommendation: Option A** — standard production pattern for BERT-class NLP in streaming.

## 4. Serving best practices

- **Engine: ONNX Runtime** (`optimum[onnxruntime]`). CPU 1.5-3x vs PyTorch eager; **dynamic int8 quantization** +2-4x. PyTorch simplest but slowest CPU. TensorRT only if GPU later. https://onnxruntime.ai/docs/
- **Dynamic batching:** accumulate up to max_batch_time (20-50ms) → big win at 17-167 msg/s. FastAPI: process-wide model singleton + asyncio semaphore + internal queue.
- **Connection pooling:** httpx/aiohttp keep-alive pool; one client per executor (per JVM, share across partitions).
- **Caching:** normalized-text LRU in service (social streams 10-30% duplicate). Hash = normalized diacritics + lowercased.
- **Cost:** single 4-8 vCPU CPU node (c5.2xlarge-class ~$0.10-0.30/hr) comfortably serves 10K msg/min. ~$75-220/mo on-demand. GPU T4 unnecessary.

## 5. Cold-start / fallback (hybrid)

- **Language routing:** fastText `lid.176` or diacritic heuristic → VN vs EN.
- Primary: **PhoBERT fine-tune** for VN; EN either same PhoBERT (bilingual fine-tune) or keep VADER.
- **Keep VADER as EN fallback** when service down (circuit breaker, timeout → fallback in UDF).
- **VN fallback: underthesea** lexicon when VN model unavailable (better than nothing, visibly worse accuracy).
- Spark-side timeout on service calls so dead service can't stall micro-batch.

## Recommendation (one line)
PhoBERT-base-v2 fine-tune, ONNX Runtime, int8-quantized, dynamic-batching batch endpoint in FastAPI; Spark calls from `mapPartitions` with pooled HTTP + LRU cache; VADER/underthesea as language-aware fallbacks.

## Risks
- **AGPL-3.0 phobert-base-v2** — legal review; XLM-R (MIT) is clean fallback at 2-3 accuracy pts cost.
- Word-segmentation dependency (VnCoreNLP) — extra preprocessing + failure mode; must run in same service.
- Community checkpoints unvalidated — budget fine-tuning on own labeled data (~1-2K samples).
- VN social slang/teencode drift → periodic re-eval.
- VADER fallback for VN near-useless — never route VN→VADER silently.

## Unresolved questions
1. Candidate fine-tune accuracy on UIT-ViSD — unverified; run own eval.
2. Original `vinai/phobert-base` license (MIT?) — unverified.
3. Is FastAPI microservice CPU-only today, and does it share Spark executors' host? (Affects batch/GPU plan.)
4. Peak burst vs sustained rate, and Spark batch interval — determines batch size.
5. Does EN need same endpoint or separate VADER is fine?
