"""
Fallback sentiment adapters — used when the primary XLM-R model / ONNX
endpoint is unavailable (circuit breaker open, timeout, model missing).

All adapters return the SAME schema as the model path:
    {"score": float, "label": "POSITIVE"|"NEGATIVE"|"NEUTRAL"}

Rules (never route Vietnamese silently to VADER — it scores ~0):
  - EN  → VADER (lexicon, well-tested for English)
  - VN  → underthesea (Vietnamese lexicon) if available, else neutral
  - OTHER → VADER (best effort)
"""

from __future__ import annotations

import logging
from functools import lru_cache

from nlp.language_router import EN, VN, OTHER

logger = logging.getLogger("fallback")

POS, NEG, NEU = "POSITIVE", "NEGATIVE", "NEUTRAL"


def _label_from_compound(compound: float) -> str:
    if compound >= 0.05:
        return POS
    if compound <= -0.05:
        return NEG
    return NEU


# ---------------------------------------------------------------------------
# VADER (English)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _vader_analyzer():
    try:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
        return SentimentIntensityAnalyzer()
    except ImportError:
        logger.warning("vaderSentiment not installed — EN fallback disabled")
        return None


def vader_sentiment(text: str) -> dict:
    """VADER compound score → standard dict. Falls back to neutral on error."""
    analyzer = _vader_analyzer()
    if analyzer is None or not text.strip():
        return {"score": 0.0, "label": NEU}
    try:
        compound = analyzer.polarity_scores(text)["compound"]
    except Exception as exc:
        logger.error("VADER failed: %s", exc)
        compound = 0.0
    return {"score": round(compound, 4), "label": _label_from_compound(compound)}


# ---------------------------------------------------------------------------
# underthesea (Vietnamese lexicon)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _utsea_classifier():
    try:
        from underthesea import sentiment as _sentiment
        return _sentiment
    except ImportError:
        logger.warning("underthesea not installed — VN fallback disabled")
        return None


def underthesea_sentiment(text: str) -> dict:
    """underthesea 'sentiment' → map label to our schema."""
    fn = _utsea_classifier()
    if fn is None or not text.strip():
        return {"score": 0.0, "label": NEU}
    try:
        raw = fn(text)  # typically 'positive' | 'negative' | 'neutral'
        raw_l = str(raw).lower()
        if "positive" in raw_l:
            return {"score": 0.5, "label": POS}
        if "negative" in raw_l:
            return {"score": -0.5, "label": NEG}
        return {"score": 0.0, "label": NEU}
    except Exception as exc:
        logger.error("underthesea failed: %s", exc)
        return {"score": 0.0, "label": NEU}


# ---------------------------------------------------------------------------
# Router entrypoint
# ---------------------------------------------------------------------------
def fallback_sentiment(text: str, language: str) -> dict:
    """Pick the right fallback for *language* (one of router constants)."""
    if language == VN:
        return underthesea_sentiment(text)
    # EN and OTHER → VADER (English lexicon handles mixed best-effort)
    return vader_sentiment(text)
