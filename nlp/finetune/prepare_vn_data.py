"""
Prepare Vietnamese sentiment training data from public HuggingFace datasets.

Sources (real Vietnamese social/e-commerce comments with labels):
  1. minhtoan/vietnamese-comment-sentiment — Facebook + news comments
     (labels: Tích cực / Tiêu cực / Trung lập)
  2. anotherpolarbear/vietnamese-sentiment-analysis — e-commerce reviews
     (labels: 1..5 Likert scale)

Normalizes to 3-class POSITIVE/NEGATIVE/NEUTRAL, optionally undersamples the
majority class for balance, and writes CSVs consumed by
`nlp/finetune/train_sentiment.py` (columns: text,label).

Usage:
    python nlp/finetune/prepare_vn_data.py --out data/ [--balance]
"""
import argparse
import csv
import html
import os
import re
from collections import Counter

from datasets import load_dataset

MAIN_LABEL_MAP = {
    "tích cực": "POSITIVE", "positive": "POSITIVE",
    "tiêu cực": "NEGATIVE", "negative": "NEGATIVE",
    "trung lập": "NEUTRAL", "neutral": "NEUTRAL",
}

LIKERT_MAP = {
    "1": "NEGATIVE", "2": "NEGATIVE", "3": "NEUTRAL",
    "4": "POSITIVE", "5": "POSITIVE",
}


def load_rows(ds_name, extract_row, max_rows):
    """Stream a HF dataset, apply extract_row(row)->(text,label) filter."""
    ds = load_dataset(ds_name, streaming=True, split="train")
    rows = []
    for row in ds:
        out = extract_row(row)
        if out is None or len(out[0]) < 10:
            continue
        rows.append(out)
        if max_rows and len(rows) >= max_rows:
            break
    return rows


def clean_text(text: str) -> str:
    """Unescape HTML entities, strip tags/URLs, collapse whitespace.

    Facebook-sourced comments often contain HTML entities (&quot;, &amp;),
    stray tags, and URLs — all noise for the model. We keep the text but
    normalize it so training signal is cleaner.
    """
    if not text:
        return ""
    out = html.unescape(text)
    out = re.sub(r"<[^>]+>", " ", out)          # HTML tags
    out = re.sub(r"https?://\S+", " ", out)      # URLs
    out = re.sub(r"\s+", " ", out).strip()
    return out


def extract_main(row):
    """Extract (text,label) from minhtoan/vietnamese-comment-sentiment rows."""
    sent = str(row.get("Sentiment", "")).strip().lower()
    label = MAIN_LABEL_MAP.get(sent)
    if not label:
        return None
    text = clean_text(row.get("Content") or row.get("Title") or "")
    return (text, label) if len(text) >= 10 else None


def extract_likert(row):
    """Extract (text,label) from anotherpolarbear (1-5) rows."""
    label = LIKERT_MAP.get(str(row.get("label")).strip())
    if not label:
        return None
    text = clean_text(row.get("comment", ""))
    return (text, label) if len(text) >= 10 else None


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(("text", "label"))
        w.writerows(rows)
    print(f"  wrote {len(rows)} rows -> {path}")


def main():
    ap = argparse.ArgumentParser(description="Prepare VN sentiment training data")
    ap.add_argument("--out", default="data/vn/", help="output dir (keep separate from sentiment140)")
    ap.add_argument("--max-rows", type=int, default=20000, help="cap per dataset")
    ap.add_argument("--balance", action="store_true", help="undersample majority")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)

    print("[1/3] loading facebook-comment dataset (minhtoan)...")
    fb = load_rows("minhtoan/vietnamese-comment-sentiment", extract_main, args.max_rows)
    print(f"  fb rows: {len(fb)} | {dict(Counter(l for _, l in fb))}")

    print("[2/3] loading likert e-commerce dataset (anotherpolarbear)...")
    lk = load_rows("anotherpolarbear/vietnamese-sentiment-analysis", extract_likert, args.max_rows)
    print(f"  likert rows: {len(lk)} | {dict(Counter(l for _, l in lk))}")

    all_rows = fb + lk
    print(f"[3/3] combined: {len(all_rows)} | {dict(Counter(l for _, l in all_rows))}")

    if args.balance:
        min_count = min(Counter(l for _, l in all_rows).values()) or 1
        target = max(min_count, 1000)  # floor so NEG isn't tiny
        by_label = {l: [] for l in ("POSITIVE", "NEGATIVE", "NEUTRAL")}
        for t, l in all_rows:
            by_label[l].append((t, l))
        sampled = [row for l in ("POSITIVE", "NEGATIVE", "NEUTRAL") for row in by_label[l][:target]]
        all_rows = sampled
        print(f"  balanced: {len(all_rows)} | {dict(Counter(l for _, l in all_rows))}")

    split = int(len(all_rows) * 0.8)
    write_csv(os.path.join(args.out, "vn_sentiment_train.csv"), all_rows[:split])
    write_csv(os.path.join(args.out, "vn_sentiment_test.csv"), all_rows[split:])

    print("Done. Next: python nlp/finetune/train_sentiment.py --data data/vn/ --epochs 3 --export")


if __name__ == "__main__":
    main()