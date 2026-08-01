"""
Evaluate the fine-tuned sentiment model on a held-out test set, reporting
per-language accuracy / F1 so the VN vs EN trade-off is explicit.

Usage:
    python nlp/finetune/evaluate.py --checkpoint nlp/models/finetuned --data data/test
"""

import argparse
import os

import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, classification_report
from transformers import pipeline

LABELS = ["NEGATIVE", "NEUTRAL", "POSITIVE"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default="nlp/models/finetuned")
    ap.add_argument("--data", default="data/test")
    ap.add_argument("--max_samples", type=int, default=2000)
    args = ap.parse_args()

    clf = pipeline("text-classification", model=args.checkpoint, top_k=None)

    frames = []
    for fname in sorted(os.listdir(args.data)):
        if fname.endswith(".csv"):
            frames.append(pd.read_csv(os.path.join(args.data, fname))[["text", "label", "language"]])
    if not frames:
        raise SystemExit(f"No test CSVs in {args.data}")
    df = pd.concat(frames, ignore_index=True).dropna().head(args.max_samples)

    rows = []
    for text in df["text"]:
        probs = {p["label"]: p["score"] for p in clf(text)[0]}
        rows.append(max(probs, key=probs.get))
    df["pred"] = rows

    # Overall
    acc = accuracy_score(df["label"].str.upper(), df["pred"])
    f1 = f1_score(df["label"].str.upper(), df["pred"], labels=LABELS, average="weighted", zero_division=0)
    print(f"[eval] Overall  acc={acc:.4f}  f1={f1:.4f}  n={len(df)}")

    # Per language
    for lang in df["language"].unique():
        sub = df[df["language"] == lang]
        a = accuracy_score(sub["label"].str.upper(), sub["pred"])
        f = f1_score(sub["label"].str.upper(), sub["pred"], labels=LABELS, average="weighted", zero_division=0)
        print(f"[eval] {lang:<6} acc={a:.4f}  f1={f:.4f}  n={len(sub)}")


if __name__ == "__main__":
    main()
