"""
Export a fine-tuned HF checkpoint to ONNX int8 for the NLP service.

Standalone wrapper around optimum so the runtime service never needs
transformers/optimum — only onnxruntime.

Usage:
    python scripts/export_onnx.py --checkpoint nlp/models/finetuned \
        --out nlp/models/xlmr-int8.onnx --tokenizer-out nlp/models/tokenizer

Requires (export-time only): pip install optimum optimum[onnxruntime]
"""

import argparse
import os
import shutil

TASK = "text-classification"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True, help="HF checkpoint dir")
    ap.add_argument("--out", default="nlp/models/xlmr-int8.onnx")
    ap.add_argument("--tokenizer-out", default="nlp/models/tokenizer")
    ap.add_argument("--skip-quantize", action="store_true", help="skip int8 quantization")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    # Export to ONNX
    from transformers import AutoTokenizer
    from optimum.exporters.onnx import main_export

    tmp = os.path.join(os.path.dirname(args.out), "_onnx_tmp")
    main_export(model_name_or_path=args.checkpoint, output=tmp, task=TASK, opset=14)

    # Quantize to dynamic int8 (best CPU speedup) unless skipped
    if not args.skip_quantize:
        try:
            from optimum.onnxruntime import ORTQuantizer
            from optimum.onnxruntime.configuration import AutoQuantizationConfig

            quantizer = ORTQuantizer.from_pretrained(os.path.join(tmp, "model.onnx"))
            dqconfig = AutoQuantizationConfig.avx512_vnni(is_static=False)
            quantizer.quantize(save_dir=tmp, quantization_config=dqconfig)
            print("[onnx] int8 quantization applied")
        except Exception as exc:
            print(f"[onnx] int8 skipped: {exc}")

    # Move artifacts
    src = os.path.join(tmp, "model_quantized.onnx")
    if not os.path.exists(src):
        src = os.path.join(tmp, "model.onnx")
    shutil.copy(src, args.out)
    print(f"[onnx] model -> {args.out}")

    os.makedirs(args.tokenizer_out, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(args.checkpoint)
    tokenizer.save_pretrained(args.tokenizer_out)
    print(f"[onnx] tokenizer -> {args.tokenizer_out}")

    shutil.rmtree(tmp, ignore_errors=True)
    print("[onnx] done")


if __name__ == "__main__":
    main()
