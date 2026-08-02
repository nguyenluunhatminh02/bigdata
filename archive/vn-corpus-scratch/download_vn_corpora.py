"""
Vietnamese public-corpus downloader — stream large pre-collected corpora
from HuggingFace and convert them into the same clean, training-ready
gzip JSONL format as the news crawler.

Unlike the crawler (which discovers fresh articles one by one), this script
pulls from existing web dumps (mC4 / OSCAR / Wikipedia Vietnamese), so it
can reach the 10GB target in hours instead of months. Output rows contain
the same fields as crawler shards: url, title, source, text, crawled_at.

Preprocessing is identical to the crawler (Unicode NFC, noise removal,
content-hash dedup) so both pipelines can be mixed during training.

Usage:
    python scripts/download_vn_corpora.py --out-dir data/vn_corpus
    python scripts/download_vn_corpora.py --source wikipedia --out-dir data/vn_corpus
    python scripts/download_vn_corpora.py --source oscar --out-dir data/vn_corpus --max-mb 5000
    python scripts/download_vn_corpora.py --all --out-dir data/vn_corpus --max-mb 10000
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)

from vn_text_clean import clean_vn_text  # noqa: E402

log = logging.getLogger("vn_corpus_downloader")

MIN_TEXT = 200
MAX_TEXT = 30_000
SHARD_ROWS = 25_000          # rows per gzip shard
SHARD_SECONDS = 60           # max time between shard flushes
STATS_INTERVAL = 30

VIETNAMESE_RE = re.compile(
    r"[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩị"
    r"òóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]"
)


def _is_vietnamese(text: str) -> bool:
    return len(VIETNAMESE_RE.findall(text)) >= 5


def _iter_parquet_shard(tmp_path: str) -> Iterator[dict[str, Any]]:
    """Yield rows from a local parquet file; closes cleanly on GeneratorExit."""
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(tmp_path)
    try:
        for batch in pf.iter_batches(batch_size=10_000):
            for row in batch.to_pylist():
                yield {
                    "url": str(row.get("url", "")),
                    "title": "",
                    "source": "mC4_vi",
                    "text": str(row.get("text", "")),
                    "timestamp": "",
                }
    finally:
        del pf


def _rows_c4() -> Iterator[dict[str, Any]]:
    """allenai/c4 Vietnamese (mC4 subset) — stream parquet shards directly.

    Uses the datasets-server /parquet endpoint instead of load_dataset to
    avoid scanning the huge multilingual directory tree at startup, and to
    free each downloaded shard immediately (limited disk space).
    """
    import tempfile

    import requests

    resp = requests.get(
        "https://datasets-server.huggingface.co/parquet?dataset=allenai/c4&config=vi",
        timeout=60,
    )
    resp.raise_for_status()
    urls = [f["url"] for f in resp.json()["parquet_files"]]
    urls = list(dict.fromkeys(urls))  # dedup (server can repeat shard names)
    log.info("mC4: %d parquet shards", len(urls))

    for url in urls:
        tmp_path = None
        gen = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as tmp:
                tmp_path = tmp.name
                log.info("Downloading %s", url.rsplit("/", 1)[-1])
                with requests.get(url, stream=True, timeout=600) as r:
                    r.raise_for_status()
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        tmp.write(chunk)
            gen = _iter_parquet_shard(tmp_path)
            yield from gen
        except GeneratorExit:
            if gen is not None:
                gen.close()
            return
        except Exception as exc:
            log.error("mC4 shard failed: %s", exc)
        finally:
            if gen is not None:
                gen.close()
            if tmp_path:
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError:
                    pass


def _rows_oscar() -> Iterator[dict[str, Any]]:
    """OSCAR 2301 Vietnamese — web crawl text (requires HF agreement)."""
    from datasets import load_dataset

    ds = load_dataset("oscar-corpus/OSCAR-2301", "vi", split="train", streaming=True)
    for row in ds:
        yield {
            "url": "",
            "title": "",
            "source": "oscar_vi",
            "text": str(row.get("text", "")),
            "timestamp": "",
        }


def _rows_wikipedia() -> Iterator[dict[str, Any]]:
    """Vietnamese Wikipedia dump — clean, high-quality text."""
    from datasets import load_dataset

    ds = load_dataset("wikimedia/wikipedia", "20231101.vi", split="train", streaming=True)
    for row in ds:
        text = str(row.get("text", ""))
        text = re.sub(r"\{\{[^}]*\}\}", " ", text)  # strip templates
        yield {
            "url": str(row.get("url", "")),
            "title": clean_vn_text(str(row.get("title", ""))),
            "source": "wikipedia_vi",
            "text": text,
            "timestamp": "",
        }


SOURCES = {
    "c4": _rows_c4,
    "oscar": _rows_oscar,
    "wikipedia": _rows_wikipedia,
}


class Dedup:
    """SQLite content-hash dedup shared with the crawler format."""

    def __init__(self, db_path: Path) -> None:
        self._conn = sqlite3.connect(str(db_path))
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS seen_text (text_hash TEXT PRIMARY KEY)"
        )
        self._conn.commit()
        self._pending: list[str] = []
        self._dup = 0

    def is_dup(self, text_hash: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM seen_text WHERE text_hash=?", (text_hash,)
        ).fetchone()
        return row is not None

    def mark(self, text_hash: str) -> None:
        self._pending.append(text_hash)
        if len(self._pending) >= 500:
            self.flush()

    def flush(self) -> None:
        if not self._pending:
            return
        self._conn.executemany(
            "INSERT OR IGNORE INTO seen_text (text_hash) VALUES (?)",
            [(h,) for h in self._pending],
        )
        self._conn.commit()
        self._pending.clear()

    @property
    def duplicates(self) -> int:
        return self._dup

    def close(self) -> None:
        self.flush()
        self._conn.close()


class Stats:
    def __init__(self) -> None:
        self.read = 0
        self.written = 0
        self.dup_text = 0
        self.skipped_short = 0
        self.skipped_lang = 0
        self.bytes_written = 0
        self.t0 = time.time()

    def rate(self) -> float:
        elapsed = max(time.time() - self.t0, 1e-9)
        return self.written / elapsed

    def summary(self) -> str:
        mb = self.bytes_written / (1024 * 1024)
        return (
            f"read={self.read} written={self.written} ({mb:.1f} MB) "
            f"short_skip={self.skipped_short} lang_skip={self.skipped_lang} "
            f"rate={self.rate():.2f} doc/s"
        )


def _write_shard(out_dir: Path, source: str, rows: list[dict[str, Any]], index: int) -> None:
    path = out_dir / (
        f"shard_{datetime.now(timezone.utc):%Y%m%d}_{source}{index:03d}.jsonl.gz"
    )
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for record in rows:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    log.info("Shard written: %s (%d rows)", path.name, len(rows))


def run(source: str, out_dir: Path, budget: "Budget") -> int:
    log.info(
        "Download start: source=%s out=%s remaining=%.0f MB",
        source,
        out_dir,
        budget.remaining_mb(),
    )

    dedup = Dedup(out_dir / "checkpoint.db")
    stats = Stats()

    rows: list[dict[str, Any]] = []
    shard_index = 0
    last_stats = time.time()
    last_flush = time.time()

    def flush_if_due() -> None:
        nonlocal shard_index, rows, last_flush
        if len(rows) >= SHARD_ROWS or (rows and time.time() - last_flush >= SHARD_SECONDS):
            _write_shard(out_dir, source, rows, shard_index)
            shard_index += 1
            rows = []
            last_flush = time.time()

    try:
        for item in SOURCES[source]():
            stats.read += 1

            text = clean_vn_text(item["text"])
            if len(text) < MIN_TEXT:
                stats.skipped_short += 1
                continue
            text = text[:MAX_TEXT]
            if not _is_vietnamese(text):
                stats.skipped_lang += 1
                continue

            text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if dedup.is_dup(text_hash):
                stats.dup_text += 1
                continue

            record = {
                "url": item["url"],
                "title": item["title"],
                "source": item["source"],
                "published_ts": 0.0,
                "crawled_at": datetime.now(timezone.utc).isoformat(),
                "text": text,
            }
            rows.append(record)
            dedup.mark(text_hash)
            stats.bytes_written += len(text.encode("utf-8"))
            stats.written += 1
            budget.consume(len(text.encode("utf-8")))

            flush_if_due()

            if budget.exhausted:
                log.info("Reached total budget (%.0f MB) — stopping", budget.limit_mb())
                break

            if time.time() - last_stats >= STATS_INTERVAL:
                log.info("STATUS %s | budget_left=%.1f MB", stats.summary(), budget.remaining_mb())
                last_stats = time.time()
    except KeyboardInterrupt:
        log.info("Interrupted — flushing partial batch")
    except Exception as exc:
        log.error("Source %s failed: %s", source, exc)
        dedup.close()
        return 1

    if rows:
        _write_shard(out_dir, source, rows, shard_index)
        shard_index += 1

    dedup.close()
    mb = stats.bytes_written / (1024 * 1024)
    log.info(
        "DONE %s | duplicates=%d | shards=%d | budget_left=%.1f MB",
        stats.summary(),
        dedup.duplicates,
        shard_index,
        budget.remaining_mb(),
    )
    log.info("Output: %s (%.1f MB)", out_dir, mb)
    return 0 if stats.written else 1


class Budget:
    """Shared byte budget across all sources — total corpus stops at 10GB."""

    def __init__(self, max_mb: float | None) -> None:
        self._limit = (max_mb or float("inf")) * 1024 * 1024
        self._used = 0

    def consume(self, nbytes: int) -> None:
        self._used += nbytes

    def remaining_mb(self) -> float:
        return max((self._limit - self._used) / (1024 * 1024), 0.0)

    def limit_mb(self) -> float:
        return self._limit / (1024 * 1024)

    @property
    def exhausted(self) -> bool:
        return self._used >= self._limit


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--source",
        choices=[*SOURCES.keys(), "all"],
        default="all",
        help="corpus to download (default: all)",
    )
    ap.add_argument("--out-dir", default="data/vn_corpus", help="output directory")
    ap.add_argument(
        "--max-mb",
        type=float,
        default=10000,
        help="stop after N MB of cleaned text total (default: 10000 = 10GB)",
    )
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Keep HF downloads inside the project so cache can be cleaned between sources
    hf_cache = out_dir / ".hf_cache"
    os.environ.setdefault("HF_HOME", str(hf_cache))
    os.environ.setdefault("HF_DATASETS_CACHE", str(hf_cache / "datasets"))

    budget = Budget(args.max_mb)
    sources = [args.source] if args.source != "all" else list(SOURCES.keys())
    for src in sources:
        if budget.exhausted:
            break
        log.info("=== Source: %s ===", src)
        run(src, out_dir, budget)
        # Free parquet cache from the finished source (disk is limited)
        if hf_cache.exists():
            shutil.rmtree(hf_cache, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
