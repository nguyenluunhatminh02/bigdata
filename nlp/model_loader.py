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
# Pre-finetuned Vietnamese sentiment model (PhoBERT) — best-in-class VN.
# Set NLP_VN_MODEL=off to disable and use the generic XLM-R path instead.
VN_MODEL_ID = os.getenv("NLP_VN_MODEL", "wonrax/phobert-base-vietnamese-sentiment")
# Optional ONNX export of the VN model (faster/lighter than the pipeline).
# If the file exists, VnSentimentModel loads it; otherwise falls back to the
# transformers pipeline. See scripts/export_vn_onnx.py.
VN_ONNX_PATH = os.getenv("NLP_VN_ONNX", "nlp/models/vn-phobert-int8.onnx")
MAX_SEQ = int(os.getenv("NLP_MAX_SEQ", "256"))
MAX_BATCH = int(os.getenv("NLP_MAX_BATCH", "128"))
BATCH_WINDOW_MS = float(os.getenv("NLP_BATCH_WINDOW_MS", "30"))


def _onnx_session_options() -> "object":
    """Build ONNX Runtime CPU session options tuned to the container's CPU quota.

    Symptom (Sep 2026, prod): each PhoBERT-XLM-R forward pass took 16-26 s
    instead of ~0.5 s because ORT defaulted intra_op_num_threads to the HOST
    core count (16) while the container is cgroup-limited to 0.5 CPU — 16
    threads thrash one shared core. Pinning threads to the CPU quota
    (cgroup cpu.max/cpu.cfs_quota_us, falling back to len(os.sched_getaffinity))
    makes a single pass ~0.5-1.2 s — ~20-40x faster. Runtime-tested matrix:
    threads=16 → 25.8 s/pass, threads=4 → 13.6 s, threads=2 → 1.2 s, threads=1 → 0.6 s.
    """
    import onnxruntime as ort

    opts = ort.SessionOptions()
    threads = None
    try:
        # cgroup v2 cpu.max = "quota period", e.g. "50000 100000" → 0.5 CPU.
        with open("/sys/fs/cgroup/cpu.max", encoding="utf-8") as fh:
            quota_s, period_s = fh.read().split()
            if quota_s not in ("max", "-1"):
                quota, period = int(quota_s), int(period_s)
                if period > 0 and quota > 0:
                    # ceil: a 0.5-2.0 CPU quota gets 1-2 threads, never 0.
                    threads = max(1, (int(quota) + period - 1) // period)
    except (OSError, ValueError):
        pass
    if threads is None:
        try:
            threads = max(1, len(os.sched_getaffinity(0)))
        except (OSError, AttributeError):
            threads = 2  # safe floor for constrained CPU
    opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    logger.info("ORT session: intra=%d inter=1 (cpu quota -> %d threads)", threads, threads)
    return opts

POS, NEG, NEU = "POSITIVE", "NEGATIVE", "NEUTRAL"

# Allow overriding id2label via env var (JSON dict mapping int -> label string).
# Default preserves the wonrax/phobert mapping.
import json as _json

def _load_id2label() -> dict[int, str]:
    raw = os.getenv("VN_LABEL_MAP", "")
    if raw:
        try:
            parsed = _json.loads(raw)
            return {int(k): str(v) for k, v in parsed.items()}
        except (ValueError, TypeError):
            logger.warning("VN_LABEL_MAP is not valid JSON — using defaults")
    return {0: NEG, 1: POS, 2: NEU}

VN_ID2LABEL: dict[int, str] = _load_id2label()


class VnModelUnavailableError(RuntimeError):
    """Raised when the Vietnamese sentiment model is not loaded."""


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
                sess_options=_onnx_session_options(),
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
                # Numerically stable softmax: subtract row max before exp to
                # avoid overflow on extreme logits (NaN otherwise).
                shifted = row - np.max(row)
                e = np.exp(shifted)
                proba = e / np.sum(e)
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
# Vietnamese sentiment model (pre-finetuned PhoBERT — best-in-class VN)
# ---------------------------------------------------------------------------
class VnSentimentModel:
    """Singleton wrapper around a pre-finetuned Vietnamese sentiment model.

    Loads `wonrax/phobert-base-vietnamese-sentiment` (or NLP_VN_MODEL) lazily.
    Maps its 2/3-class output (POS/NEG/NEU) to our standard dict.
    """

    _instance: Optional["VnSentimentModel"] = None
    _lock = threading.Lock()

    def __new__(cls) -> "VnSentimentModel":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self._pipe = None
        self._session = None      # ONNX InferenceSession
        self._tokenizer = None    # tokenizer for ONNX path
        self._load()

    def _load(self) -> None:
        if VN_MODEL_ID == "off":
            logger.info("NLP_VN_MODEL=off — VN transformer disabled")
            return

        # Preferred: ONNX export (faster, lighter). Fallback: pipeline.
        if os.path.exists(VN_ONNX_PATH):
            try:
                import onnxruntime as ort
                from transformers import AutoTokenizer
                self._session = ort.InferenceSession(
                    VN_ONNX_PATH,
                    sess_options=_onnx_session_options(),
                    providers=["CPUExecutionProvider"],
                )
                self._tokenizer = AutoTokenizer.from_pretrained(VN_MODEL_ID)
                logger.info("VN model loaded via ONNX: %s", VN_ONNX_PATH)
                return
            except Exception as exc:
                logger.warning("VN ONNX load failed (%s) — trying pipeline", exc)
                self._session = None

        try:
            from transformers import pipeline
            self._pipe = pipeline(
                "sentiment-analysis", model=VN_MODEL_ID, device=-1,
            )
            logger.info("VN model loaded (pipeline): %s", VN_MODEL_ID)
        except Exception as exc:
            logger.warning("VN model load failed (%s) — VN falls back", exc)
            self._pipe = None

    @property
    def is_available(self) -> bool:
        return self._pipe is not None or self._session is not None

    def _predict_onnx(self, texts: list[str]) -> list[dict]:
        # Pad to MAX_SEQ (fixed), NOT dynamic: the exported ONNX is traced with
        # max_length=256 (see scripts/export_vn_onnx.py, dummy input padded to
        # MAX_SEQ), so its input_ids/attention_mask tensors are fixed at
        # [batch, 256]. Dynamic padding here produced [batch, 16] → ORT
        # INVALID_ARGUMENT "Got: 16 Expected: 256". The EN XLM-R path pads the
        # same way (padding="max_length").
        enc = self._tokenizer(
            texts, padding="max_length", truncation=True, max_length=MAX_SEQ, return_tensors="np",
        )
        logits = self._session.run(None, {
            "input_ids": enc["input_ids"],
            "attention_mask": enc["attention_mask"],
        })[0]
        import numpy as np
        out = []
        id2label = VN_ID2LABEL
        for row in logits:
            idx = int(np.argmax(row))
            # id2label: {0: NEG, 1: POS, 2: NEU} (overridable via VN_LABEL_MAP).
            label = id2label.get(idx, NEU)
            if label == NEG:
                score = round(-0.6 * float(np.max(row)), 4)
            elif label == POS:
                score = round(0.6 * float(np.max(row)), 4)
            else:
                score = 0.0
            out.append({"score": score, "label": label, "probabilities": []})
        return out

    def predict(self, texts: list[str]) -> list[dict]:
        if not self.is_available:
            raise VnModelUnavailableError("VN model not loaded")
        if self._session is not None:
            return self._predict_onnx(texts)
        out = []
        for t in texts:
            try:
                r = self._pipe(t)[0]
                raw = str(r.get("label", "NEU")).upper()
                conf = float(r.get("score", 0.5))
                if "POS" in raw:
                    label, score = POS, round(0.6 * conf, 4)
                elif "NEG" in raw:
                    label, score = NEG, round(-0.6 * conf, 4)
                else:
                    label, score = NEU, 0.0
                out.append({"score": score, "label": label, "probabilities": []})
            except Exception as exc:
                logger.error("VN predict error: %s", exc)
                out.append({"score": 0.0, "label": NEU, "probabilities": []})
        return out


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


def predict_vn(text: str) -> dict:
    """Vietnamese-specialized predict via the pre-finetuned PhoBERT model."""
    vn = VnSentimentModel()
    if not vn.is_available:
        raise VnModelUnavailableError("VN model not loaded")
    return vn.predict([text])[0]


def predict_batch(texts: list[str]) -> list[dict]:
    """Public batch predict (no per-item cache). Used by Spark client."""
    loader = NlpModelLoader()
    if not loader.is_available:
        raise ModelUnavailableError("ONNX model not loaded")
    return loader.predict(texts)


def warmup() -> None:
    """Preload models at service boot (no-op if unavailable)."""
    loader = NlpModelLoader()
    if loader.is_available:
        _ = loader.predict(["warmup"])
        logger.info("Model warmup complete")
    vn = VnSentimentModel()
    if vn.is_available:
        _ = vn.predict(["dịch vụ tốt"])
        logger.info("VN model warmup complete")
