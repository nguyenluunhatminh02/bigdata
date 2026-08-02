"""
Export the pre-finetuned Vietnamese sentiment model (PhoBERT) to ONNX int8.

Runtime (no GPU needed) — exports wonrax/phobert-base-vietnamese-sentiment
to nlp/models/vn-phobert-int8.onnx + tokenizer dir. The NLP service's
VnSentimentModel loads this ONNX when present (faster, lighter) and falls
back to the transformers pipeline otherwise.

Usage:
    python scripts/export_vn_onnx.py
    # overrides:
    NLP_VN_MODEL=wonrax/phobert-base-vietnamese-sentiment \
    ONNX_OUT=nlp/models/vn-phobert-int8.onnx \
      python scripts/export_vn_onnx.py
"""

import os
import sys

_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

MODEL_ID = os.getenv("NLP_VN_MODEL", "wonrax/phobert-base-vietnamese-sentiment")
ONNX_OUT = os.getenv("ONNX_OUT", "nlp/models/vn-phobert-int8.onnx")
TOKENIZER_OUT = os.getenv("NLP_TOKENIZER_DIR", "nlp/models/vn-tokenizer")
MAX_SEQ = int(os.getenv("NLP_MAX_SEQ", "256"))


def main():
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    os.makedirs(os.path.dirname(ONNX_OUT), exist_ok=True)
    print(f"[export] loading {MODEL_ID} ...")
    model = AutoModelForSequenceClassification.from_pretrained(MODEL_ID)
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    model.eval()

    # Build a dummy input for tracing
    dummy = tokenizer("dịch vụ tốt", return_tensors="pt", max_length=MAX_SEQ, padding="max_length", truncation=True)

    print("[export] tracing to ONNX ...")
    # dynamo=False uses the legacy tracer (no onnxscript dependency).
    torch.onnx.export(
        model,
        (dummy["input_ids"], dummy["attention_mask"]),
        ONNX_OUT,
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamic_axes={
            "input_ids": {0: "batch"},
            "attention_mask": {0: "batch"},
            "logits": {0: "batch"},
        },
        opset_version=14,
        do_constant_folding=True,
        dynamo=False,
    )
    print(f"[export] model -> {ONNX_OUT}")

    # Quantize to dynamic int8 (CPU speedup) via onnxruntime quantizer
    try:
        from onnxruntime.quantization import quantize_dynamic, QuantType
        quant_path = ONNX_OUT.replace(".onnx", "_int8.onnx")
        quantize_dynamic(ONNX_OUT, quant_path, weight_type=QuantType.QUInt8)
        os.replace(quant_path, ONNX_OUT)  # int8 becomes the shipped artifact
        print(f"[export] int8 quantized -> {ONNX_OUT}")
    except Exception as exc:
        print(f"[export] int8 skipped ({exc}) — keeping fp32")

    tokenizer.save_pretrained(TOKENIZER_OUT)
    print(f"[export] tokenizer -> {TOKENIZER_OUT}")
    print("[export] done.")


if __name__ == "__main__":
    main()
