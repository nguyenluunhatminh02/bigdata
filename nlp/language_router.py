"""
Language router — detects Vietnamese vs English so the NLP service can pick
the right sentiment model (XLM-R handles both, but fallbacks differ).

Primary: fastText ``lid.176`` (tiny ~1MB .bin, permissive license).
Fallback: Vietnamese-diacritic heuristic from ``nlp.preprocess`` (offline,
no dependency). Used when fasttext-wheel is not installed on the container.
"""

from __future__ import annotations

import logging
import os
import re
from functools import lru_cache

from nlp.preprocess import detect_vietnamese

logger = logging.getLogger("language_router")

# Language codes we map everything into.
VN = "VIETNAMESE"
EN = "ENGLISH"
OTHER = "OTHER"

# fastText lid.176 model location (downloaded at build time).
_LID_PATH = os.getenv("FASTTEXT_LID_PATH", "nlp/models/lid.176.bin")

_ft = None  # fasttext model singleton (lazy)


def _load_fasttext():
    """Load the fastText language-identification model once (lazy)."""
    global _ft
    if _ft is not None:
        return _ft
    if not os.path.exists(_LID_PATH):
        logger.warning("fastText lid.176 not found at %s — using heuristic", _LID_PATH)
        return None
    try:
        import fasttext
        _ft = fasttext.load_model(_LID_PATH)
        logger.info("fastText lid.176 loaded (%d bytes)", os.path.getsize(_LID_PATH))
    except Exception as exc:  # ImportError or corrupt model
        logger.warning("fastText load failed (%s) — using heuristic", exc)
        _ft = None
    return _ft


# Very common Vietnamese words — used to catch teencode/no-diacritic VN text
# that the diacritic heuristic can't see ("son tung hat qua hay"). Both accented
# and ASCII-only forms are included.
_VIET_STOPWORDS = frozenset({
    # accented
    "của", "không", "hay", "quá", "thật", "một", "những", "rất", "đẹp", "tốt",
    "tuyệt", "người", "được", "còn", "đã", "và", "là", "có", "với", "này", "đó",
    "tôi", "bạn", "em", "anh", "chị", "chúng", "nhưng", "vì", "nên", "thì", "mà",
    # ASCII-only (teencode)
    "cua", "khong", "hay", "qua", "that", "mot", "nhung", "rat", "dep", "tot",
    "tuyet", "nguoi", "duoc", "con", "da", "va", "la", "co", "voi", "nay", "do",
    "toi", "ban", "em", "anh", "chi", "chung", "nhung", "vi", "nen", "thi", "ma",
    "khong", "nghe", "hat", "xem", "bai", "bai", "cua", "rat", "gioi", "lam",
})


@lru_cache(maxsize=4096)
def detect_language(text: str) -> str:
    """Return one of VIETNAMESE / ENGLISH / OTHER.

    Uses fastText when available; falls back to heuristics (diacritics OR
    common Vietnamese stopwords for teencode/no-diacritic text).
    Result is cached (social streams have heavy duplication).
    """
    if not text or not text.strip():
        return OTHER

    model = _load_fasttext()
    if model is not None:
        try:
            lang, _conf = model.predict(text.strip().replace("\n", " "), k=1)
            code = lang[0].replace("__label__", "")
            if code == "vi":
                return VN
            if code in ("en", "eng"):
                return EN
            return OTHER
        except Exception:
            pass  # fall through to heuristics

    # Heuristic 1: Vietnamese diacritics are a strong signal.
    if detect_vietnamese(text):
        return VN

    # Heuristic 2: teencode / no-diacritic VN — count common VN words.
    # Only triggers when there are several (avoid false positives on short EN).
    words = set(re.findall(r"[a-zà-ỹ]+", text.lower()))
    hits = len(words & _VIET_STOPWORDS)
    if len(words) >= 2 and hits >= max(2, len(words) // 3):
        return VN

    return EN  # default to English for unaccented text


def language_code(lang: str) -> str:
    """Map router output to a short code stored in ES (vn|en|other)."""
    if lang == VN:
        return "vn"
    if lang == EN:
        return "en"
    return "other"
