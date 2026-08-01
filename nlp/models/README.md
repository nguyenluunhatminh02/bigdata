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

## To regenerate

```bash
# 1. Prepare data/CSV (text,label[,language]) for VN + EN
python nlp/finetune/train_sentiment.py --data data/ --epochs 3 --export
python nlp/finetune/evaluate.py --checkpoint nlp/models/finetuned --data data/test

# 2. Move artifacts into place
#    nlp/models/finetuned/onnx/model.onnx -> nlp/models/xlmr-int8.onnx
#    nlp/models/finetuned/ -> nlp/models/tokenizer/
```
