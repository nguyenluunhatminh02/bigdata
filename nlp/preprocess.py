"""
Canonical text preprocessing shared by Spark (streaming) and the FastAPI NLP
service. DRY: both pipelines must produce identical cleaning so sentiment
scores are stable regardless of which path a document flows through.

Key difference vs. the old ``[^a-zA-Z\\s]``-style cleaning: this cleaner is
Unicode-safe and keeps Vietnamese diacritics, so "sản phẩm tệ" is not reduced
to "sn phm t".
"""

from __future__ import annotations

import re
import unicodedata

# Common emoji → sentiment word normalization
EMOJI_MAP: dict[str, str] = {
    '😊': ' happy ', '😃': ' happy ', '😄': ' happy ', '😍': ' love ', '🥰': ' love ',
    '❤️': ' love ', '👍': ' good ', '🔥': ' awesome ', '✨': ' great ', '🎉': ' celebrate ',
    '😭': ' sad ', '😢': ' sad ', '😡': ' angry ', '🤬': ' angry ', '💔': ' heartbroken ',
    '👎': ' bad ', '💩': ' terrible ', '🤮': ' disgusting ', '🤡': ' foolish ',
}

# ASCII stopwords (mirrors the old FastAPI STOPWORDS set)
STOPWORDS: frozenset[str] = frozenset({
    'a', 'about', 'above', 'after', 'again', 'against', 'all', 'am', 'an', 'and',
    'any', 'are', "aren't", 'as', 'at', 'be', 'because', 'been', 'before', 'being',
    'below', 'between', 'both', 'but', 'by', "can't", 'cannot', 'could', "couldn't",
    'did', "didn't", 'do', 'does', "doesn't", 'doing', "don't", 'down', 'during',
    'each', 'few', 'for', 'from', 'further', 'had', "hadn't", 'has', "hasn't", 'have',
    "haven't", 'having', 'he', "he'd", "he'll", "he's", 'her', 'here', "here's",
    'hers', 'herself', 'him', 'himself', 'his', 'how', "how's", 'i', "i'd", "i'll",
    "i'm", "i've", 'if', 'in', 'into', 'is', "isn't", 'it', "it's", 'its', 'itself',
    "let's", 'me', 'more', 'most', "mustn't", 'my', 'myself', 'no', 'nor', 'not',
    'of', 'off', 'on', 'once', 'only', 'or', 'other', 'ought', 'our', 'ours',
    'ourselves', 'out', 'over', 'own', 'same', "shan't", 'she', "she'd", "she'll",
    "she's", 'should', "shouldn't", 'so', 'some', 'such', 'than', 'that', "that's",
    'the', 'their', 'theirs', 'them', 'themselves', 'then', 'there', "there's",
    'these', 'they', "they'd", "they'll", "they're", "they've", 'this', 'those',
    'through', 'to', 'too', 'under', 'until', 'up', 'very', 'was', "wasn't", 'we',
    "we'd", "we'll", "we're", "we've", 'were', "weren't", 'what', "what's", 'when',
    "when's", 'where', "where's", 'which', 'while', 'who', "who's", 'whom', 'why',
    "why's", 'with', "won't", 'would', "wouldn't", 'you', "you'd", "you'll",
    "you're", "you've", 'your', 'yours', 'yourself', 'yourselves',
    'http', 'https', 'com', 'twitter', 'reddit', 'sub', 'user', 'amp', 'rt',
})

# Vietnamese characters that are strong indicators of the Vietnamese language.
_VIET_SPECIAL = frozenset("ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ")

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_MENTION_RE = re.compile(r"@\w+")
_HASHTAG_RE = re.compile(r"#\w+")
_NON_WORD_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WS_RE = re.compile(r"\s+")

_VIET_SPECIAL_RE = re.compile(r"[%s]" % re.escape("".join(_VIET_SPECIAL)))


def normalize_diacritics(text: str) -> str:
    """Decompose Vietnamese diacritics to a canonical ASCII-ish form.

    Used as part of the LRU-cache key so "sản phẩm" and "san pham" (user
    typos, teencode) collapse to the same normalized key. Keeps the original
    text for model input.
    """
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def clean_text(text: str) -> str:
    """Return cleaned body text: emoji-normalized, lowercased, token-friendly.

    - Emoji → sentiment words (😊 → "happy")
    - URLs, mentions, hashtags removed
    - Non-word chars → space (Unicode-safe: keeps Vietnamese diacritics)
    - Collapse whitespace, strip
    """
    if not text:
        return ""
    out = text
    for emoji, word in EMOJI_MAP.items():
        out = out.replace(emoji, word)
    out = _URL_RE.sub(" ", out)
    out = _MENTION_RE.sub(" ", out)
    out = _HASHTAG_RE.sub(" ", out)
    out = _NON_WORD_RE.sub(" ", out)  # Unicode-aware: keeps ắ, ộ, ...
    out = out.lower()
    out = _WS_RE.sub(" ", out).strip()
    return out


def tokenize(cleaned: str, min_len: int = 2) -> list[str]:
    """Split cleaned text into tokens, dropping stopwords and very short tokens."""
    words = cleaned.split()
    return [w for w in words if len(w) >= min_len and w not in STOPWORDS]


def preprocess_full(text: str) -> tuple[str, list[str]]:
    """End-to-end: clean_text + tokenize. Returns (cleaned, tokens)."""
    cleaned = clean_text(text)
    return cleaned, tokenize(cleaned)


def detect_vietnamese(text: str) -> bool:
    """Cheap heuristic: text contains Vietnamese-only diacritics (ă, ộ, ư...).

    Fast and offline — used as the fallback when the language router's
    fastText model is unavailable. Not perfect (mixed text, no-diacritic VN),
    but far better than assuming English.
    """
    if not text:
        return False
    return bool(_VIET_SPECIAL_RE.search(text))
