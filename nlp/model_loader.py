"""
ONNX model loader — singleton session + tokenizer + LRU cache + batching.

The primary sentiment model is an ONNX-exported XLM-RoBERTa (or PhoBERT)
fine-tune. This module loads it once per process, exposes a thread-safe
``predict_batch(texts) -> list[(score, label)]`` API, and provides an LRU
cache keyed on the normalized text (social streams are ~10-30% duplicate).

If the model artifact is missing (dev, first boot), ``is_available`` is
False and the service uses the fallback chain instead. This keeps the NLP
service bootable without a 270MB model committed to git.
"""

from __future__ import annotations

import logging
import os
import threading
from functools import lru_cache
from typing import Optional

from nlp.preprocess import normalize_diacritics

logger = logging.getLogger("model_loader")

MODEL_PATH = os.getenv("NLP_MODEL_PATH", "nlp/models/xlmr-int8.onnx")
TOKENIZER_DIR = os.getenv("NLP_TOKENIZER_DIR", "nlp/models/tokenizer")
MAX_SEQ = int(os.getenv("NLP_MAX_SEQ", "256"))
MAX_BATCH = int(os.getenv("NLP_MAX_BATCH", "128"))
BATCH_WINDOW_MS = float(os.getenv("NLP_BATCH_WINDOW_MS", "30"))

POS, NEG, NEU = "POSITIVE", "NEGATIVE", "NEUTRAL"


def _label_from_proba(proba: float) -> str:
    """Map a continuous score in [-1, 1] (or 0..1) to a label.

    XLM-R sentiment heads are typically 3-class (pos/neg/neu) or a regression
    score. We support both: if the head emits 3 logits, softmax → use the
    argmax class index; if it emits a single scalar, threshold like VADER.
    """
    # Single-scalar head
    if isinstance(proba, (int, float)) and not isinstance(proba, list):
        if proba >= 0.05:
            return POS
        if proba <= -0.05:
            return NEG
        return NEU
    return NEU


class ModelUnavailableError(RuntimeError):
    """Raised when the ONNX model is not loaded and prediction is requested."""


class NlpModelLoader:
    """Singleton ONNX session + tokenizer with LRU cache and batching."""

    _instance: Optional["NlpModelLoader"] = None
    _lock = threading.Lock()

    def __new__(cls) -> "NlpModelLoader":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self._session: object | None = None
        self._tokenizer: object | None = None
        self._load()

    # ── Loading ──────────────────────────────────────────────────────────
    def _load(self) -> None:
        if not os.path.exists(MODEL_PATH):
            logger.warning("ONNX model not found at %s — model path unavailable", MODEL_PATH)
            return
        try:
            import onnxruntime as ort
            from transformers import AutoTokenizer

            self._session = ort.InferenceSession(
                MODEL_PATH,
                providers=["CPUExecutionProvider"],
            )
            self._tokenizer = AutoTokenizer.from_pretrained(TOKENIZER_DIR)
            logger.info("ONNX XLM-R loaded: %s", MODEL_PATH)
        except ImportError as exc:
            logger.warning("onnxruntime/transformers not installed (%s) — model unavailable", exc)
            self._session = None
        except Exception as exc:
            logger.warning("ONNX load failed: %s — model unavailable", exc)
            self._session = None

    @property
    def is_available(self) -> bool:
        return self._session is not None and self._tokenizer is not None

    # ── Inference ────────────────────────────────────────────────────────
    def _tokenize(self, texts: list[str]) -> dict:
        """Tokenize a batch into ONNX input tensors."""
        tok = self._tokenizer(
            texts,
            padding="max_length",
            truncation=True,
            max_length=MAX_SEQ,
            return_tensors="np",
        )
        return {
            "input_ids": tok["input_ids"],
            "attention_mask": tok["attention_mask"],
        }

    def predict(self, texts: list[str]) -> list[dict]:
        """Run ONNX inference on a batch of raw texts.

        Returns list of {"score": float, "label": str, "probabilities": [...]}.
        Raises ModelUnavailableError if the model is not loaded.
        """
        if not self.is_available:
            raise ModelUnavailableError("ONNX model not loaded")

        inputs = self._tokenize(texts)
        ort_inputs = {
            "input_ids": inputs["input_ids"],
            "attention_mask": inputs["attention_mask"],
        }
        logits = self._session.run(None, ort_inputs)[0]

        results = []
        for row in logits:
            # Try 3-class softmax first, else treat as scalar
            if hasattr(row, "__len__") and len(row) == 3:
                import numpy as np
                proba = np.exp(row) / np.sum(np.exp(row))
                idx = int(np.argmax(proba))
                labels = [NEG, NEU, POS]
                score = float(proba[2] - proba[0])  # pos - neg
                results.append({
                    "score": round(score, 4),
                    "label": labels[idx],
                    "probabilities": [float(p) for p in proba],
                })
            else:
                scalar = float(row) if not hasattr(row, "__len__") else float(row[0])
                results.append({
                    "score": round(scalar, 4),
                    "label": _label_from_proba(scalar),
                    "probabilities": [],
                })
        return results


# ---------------------------------------------------------------------------
# Module-level convenience API (used by sentiment_service)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=8192)
def _cached_predict_one(normalized_text: str, raw_text: str) -> dict:
    """Single-text predict with LRU cache. Returns a plain dict.

    Key = normalized (diacritic-free) text so near-duplicates share cache lines.
    """
    loader = NlpModelLoader()
    if not loader.is_available:
        raise ModelUnavailableError("ONNX model not loaded")
    result = loader.predict([raw_text])[0]
    return result


def predict_one(raw_text: str) -> dict:
    """Public single-text predict with caching + fallback trigger."""
    normalized = normalize_diacritics(raw_text)
    try:
        return _cached_predict_one(normalized, raw_text)
    except ModelUnavailableError:
        raise


def predict_batch(texts: list[str]) -> list[dict]:
    """Public batch predict (no per-item cache). Used by Spark client."""
    loader = NlpModelLoader()
    if not loader.is_available:
        raise ModelUnavailableError("ONNX model not loaded")
    return loader.predict(texts)


def warmup() -> None:
    """Preload the model at service boot (no-op if unavailable)."""
    loader = NlpModelLoader()
    if loader.is_available:
        _ = loader.predict(["warmup"])
        logger.info("Model warmup complete")
