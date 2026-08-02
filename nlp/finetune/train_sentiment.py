"""
Fine-tune a multilingual sentiment model (XLM-RoBERTa) on Vietnamese +
English social text, then export to ONNX int8 via optimum.

Intended to run once on a GPU/Colab instance (the fine-tune step), not in CI.
The exported artifact (`nlp/models/xlmr-int8.onnx` + tokenizer dir) is what
the NLP service loads at runtime.

Usage:
    # Fine-tune only
    python nlp/finetune/train_sentiment.py --data data/ --epochs 3
    # Fine-tune + export ONNX int8
    python nlp/finetune/train_sentiment.py --data data/ --export

Data format (CSV): text,label  (label in POSITIVE/NEGATIVE/NEUTRAL)
  - EN source: sentiment140 subset (label mapped from 0/4 → NEGATIVE/POSITIVE)
  - VN source: UIT-ViSD / UIT-ViSFD, or your own labeled corpus
"""

import argparse
import os
import random

import pandas as pd
from sklearn.model_selection import train_test_split
from transformers import (
    AutoTokenizer,
    AutoModelForSequenceClassification,
    TrainingArguments,
    Trainer,
)

MODEL_NAME = "xlm-roberta-base"  # MIT license, no word segmentation needed
LABELS = ["NEGATIVE", "NEUTRAL", "POSITIVE"]
LABEL2ID = {l: i for i, l in enumerate(LABELS)}
ID2LABEL = {i: l for i, l in enumerate(LABELS)}
OUTPUT_DIR = os.getenv("NLP_FINETUNE_DIR", "nlp/models/finetuned")
MAX_LEN = int(os.getenv("NLP_MAX_SEQ", "256"))


def load_data(path: str) -> pd.DataFrame:
    """Load CSV(s) with columns [text, label]. Combines VN + EN sources."""
    frames = []
    for fname in sorted(os.listdir(path)):
        if not fname.endswith(".csv"):
            continue
        df = pd.read_csv(os.path.join(path, fname))
        df = df[["text", "label"]].dropna()
        df["label"] = df["label"].str.upper().str.strip()
        df = df[df["label"].isin(LABELS)]
        frames.append(df)
        print(f"[data] {fname}: {len(df):,} rows")
    if not frames:
        raise SystemExit(f"No CSV files found in {path}")
    return pd.concat(frames, ignore_index=True)


def tokenize(tokenizer, texts):
    return tokenizer(
        texts.tolist(),
        padding="max_length",
        truncation=True,
        max_length=MAX_LEN,
        return_tensors="pt",
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/", help="dir of CSV files (text,label)")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--export", action="store_true", help="export to ONNX int8 after training")
    args = ap.parse_args()

    df = load_data(args.data)
    df["label_id"] = df["label"].map(LABEL2ID)
    train_df, eval_df = train_test_split(df, test_size=0.15, random_state=42, stratify=df["label"])

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL_NAME, num_labels=len(LABELS), id2label=ID2LABEL, label2id=LABEL2ID
    )

    train_enc = tokenize(tokenizer, train_df["text"])
    eval_enc = tokenize(tokenizer, eval_df["text"])

    train_ds = _Dataset(train_enc, train_df["label_id"].values)
    eval_ds = _Dataset(eval_enc, eval_df["label_id"].values)

    training_args = TrainingArguments(
        output_dir=OUTPUT_DIR,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch,
        per_device_eval_batch_size=args.batch * 2,
        eval_strategy="epoch",  # transformers>=4.46 renamed evaluation_strategy
        save_strategy="epoch",
        logging_steps=50,
        load_best_model_at_end=True,
        metric_for_best_model="eval_accuracy",
        report_to=[],  # no wandb/tensorboard required
    )

    def compute_metrics(eval_pred):
        import numpy as np
        preds, labels = eval_pred
        preds = np.argmax(preds, axis=1)
        return {"accuracy": (preds == labels).mean()}

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
        compute_metrics=compute_metrics,
        processing_class=tokenizer,  # transformers>=5.0 renamed tokenizer=→processing_class=
    )
    trainer.train()
    trainer.save_model(OUTPUT_DIR)
    tokenizer.save_pretrained(OUTPUT_DIR)
    print(f"[done] model saved to {OUTPUT_DIR}")

    if args.export:
        _export_onnx(OUTPUT_DIR, args)


def _export_onnx(checkpoint: str, args):
    """Export the HF checkpoint to ONNX int8 via optimum."""
    print("[export] exporting to ONNX int8...")
    # Inline so transformers.onnx is only required at export time.
    from optimum.exporters.onnx import main_export

    export_dir = os.path.join(checkpoint, "onnx")
    main_export(
        model_name_or_path=checkpoint,
        output=export_dir,
        task="text-classification",
        opset=14,
    )
    # Quantize to dynamic int8 (best CPU speedup).
    try:
        from optimum.onnxruntime import ORTQuantizer
        from optimum.onnxruntime.configuration import AutoQuantizationConfig

        quantizer = ORTQuantizer.from_pretrained(os.path.join(export_dir, "model.onnx"))
        dqconfig = AutoQuantizationConfig.avx512_vnni(is_static=False)
        quantizer.quantize(
            save_dir=export_dir,
            quantization_config=dqconfig,
        )
    except Exception as exc:
        print(f"[export] int8 quantization skipped: {exc}")

    print(f"[export] ONNX artifacts in {export_dir}")
    print("  Copy model.onnx -> nlp/models/xlmr-int8.onnx")
    print("  Copy tokenizer  -> nlp/models/tokenizer/")


class _Dataset:
    """HuggingFace Dataset wrapper around pre-tokenized encodings."""

    def __init__(self, encodings, labels):
        self.encodings = encodings
        self.labels = labels

    def __getitem__(self, idx):
        item = {k: v[idx] for k, v in self.encodings.items()}
        item["labels"] = self.labels[idx]
        return item

    def __len__(self):
        return len(self.labels)


if __name__ == "__main__":
    main()
