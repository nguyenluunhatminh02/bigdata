# Model Artifacts (not committed)

This directory is gitignored. Runtime model artifacts are placed here by the
fine-tune + export workflow; they are NOT checked into version control
(too large, and provenance/license must be documented).

## Expected artifacts

| File | Source | Notes |
|---|---|---|
| `xlmr-int8.onnx` | `python nlp/finetune/train_sentiment.py --export` | ONNX Runtime int8 quantized XLM-R |
| `tokenizer/` | same command | AutoTokenizer dir |
| `lid.176.bin` | fastText lid.176 (~1MB) | language router |
| `finetuned/` | HF checkpoint | intermediate, GPU-only |

## License decision (Phase 2 gate)

Default model: **`xlm-roberta-base` (MIT)** — chosen over `vinai/phobert-base-v2`
(AGPL-3.0) to avoid license risk for the deployed service. Cost: ~1-3 accuracy
points on Vietnamese vs PhoBERT, and NO word-segmentation dependency.

If the VN accuracy gap proves unacceptable, options (each needs legal review):
- `vinai/phobert-base` (original) — license commonly cited MIT but NOT verified
- `vinai/phobert-base-v2` — AGPL-3.0 (verified on model card)

## Vietnamese data + fine-tune (real workflow)

```bash
# 1. Crawl/collect VN sentiment data (Facebook + e-commerce comments, labeled)
python nlp/finetune/prepare_vn_data.py --out data/vn/ --max-rows 40000 --balance
#   -> data/vn/vn_sentiment_train.csv (text,label), ~6K balanced rows

# 2. Fine-tune XLM-R on it (CPU works for ~6K rows; GPU/Colab for faster/more)
python nlp/finetune/train_sentiment.py --data data/vn/ --epochs 3 --export

# 3. Evaluate per-language (add a 'language' column to test CSV for VN/EN split)
python nlp/finetune/evaluate.py --checkpoint nlp/models/finetuned --data data/vn/

# 4. Move artifacts into place
#    nlp/models/finetuned/onnx/model.onnx -> nlp/models/xlmr-int8.onnx
#    nlp/models/finetuned/tokenizer -> nlp/models/tokenizer/
```

### Primary VN model (active, verified)

The NLP service now uses **`wonrax/phobert-base-vietnamese-sentiment`**
(pre-finetuned PhoBERT, ~135M) as the primary Vietnamese sentiment model —
verified on real Son Tung MTP comments (7/7 correct, incl. teencode).
Routed via `NLP_VN_MODEL` env (set `off` to disable). English uses the
XLM-R ONNX / VADER path. This is why VN accuracy is now production-usable.

The XLM-R fine-tune workflow below remains the path to a custom model when a
GPU is available (CPU fine-tune is impractical: ~8h/epoch).

### Data sources
- `minhtoan/vietnamese-comment-sentiment` — Facebook + VN news comments
  (labels: Tích cực/Tiêu cực/Trung lập). This is "crawled Facebook data".
- `anotherpolarbear/vietnamese-sentiment-analysis` — e-commerce reviews
  (1-5 Likert → POS/NEG/NEU).
Both are license-checked public HF datasets; merge + balance + clean in
`prepare_vn_data.py`.
