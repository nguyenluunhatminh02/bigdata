"""
Fallback sentiment adapters — used when the primary XLM-R model / ONNX
endpoint is unavailable (circuit breaker open, timeout, model missing).

All adapters return the SAME schema as the model path:
    {"score": float, "label": "POSITIVE"|"NEGATIVE"|"NEUTRAL"}

Rules (never route Vietnamese silently to VADER — it scores ~0):
  - EN  → VADER (lexicon, well-tested for English)
  - VN  → vn_lexicon (Vietnamese lexicon built for short/informal fan
         comments). underthesea is deliberately NOT re-consulted on a
         neutral — on short praise it misfires ("Hay quá trời" → negative)
         and honest NEUTRAL beats a wrong strong label.
  - OTHER → VADER (best effort)
"""

from __future__ import annotations

import math
import logging
import re
import unicodedata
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


def vader_sentiment(text: str | None) -> dict:
    """VADER compound score → standard dict. Falls back to neutral on error."""
    analyzer = _vader_analyzer()
    if analyzer is None or text is None or not text.strip():
        return {"score": 0.0, "label": NEU}
    try:
        compound = analyzer.polarity_scores(text)["compound"]
    except Exception as exc:
        logger.error("VADER failed: %s", exc)
        compound = 0.0
    return {"score": round(compound, 4), "label": _label_from_compound(compound)}


# ---------------------------------------------------------------------------
# Vietnamese lexicon (primary VN fallback)
# ---------------------------------------------------------------------------
# Rule-based scorer designed for short, informal Vietnamese comments (music
# videos, social posts). phoneme-based classifiers (underthesea) misfire on
# short praise phrases ("Hay quá trời" → negative), so we score by weighted
# sentiment words first and only consult underthesea when the lexicon stays
# neutral. Word matching is diacritic-insensitive with WHOLE-letter tokens so
# "hay", "hây", "Hay" and "quÁ" resolve to the same canonical entry, and
# "thay" never hits "hay".

# Positive words — (canonical form, weight). Weight >= 0.4 triggers the
# strong-positive override below; two words are allowed in one entry only
# when the phrase as a whole is the sentiment unit.
POSITIVE_WORDS = [
    # strong praise
    ("tuyệt vời", 0.9), ("dễ thương", 0.9), ("dễ mến", 0.8), ("đáng yêu", 0.8),
    ("tuyệt", 0.8), ("đỉnh", 0.8), ("xuất sắc", 0.7), ("cuốn hút", 0.7),
    ("ngọt ngào", 0.7), ("êm tai", 0.7), ("duyên dáng", 0.7), ("chúc mừng", 0.7),
    ("cưng", 0.7), ("hạnh phúc", 0.7), ("cuốn", 0.7), ("cảm động", 0.6),
    ("đáng iuu", 0.6), ("giỏi", 0.6), ("vui vẻ", 0.6), ("vui tươi", 0.6),
    ("yêu", 0.6), ("nghiện", 0.6), ("dịu dàng", 0.6), ("ấn tượng", 0.6),
    ("da diết", 0.6), ("yêu thương", 0.6), ("trìu mến", 0.6),
    # mid praise (still overrides)
    ("hay", 0.5), ("ngọt", 0.5), ("thư giãn", 0.5), ("ý nghĩa", 0.5),
    ("vui", 0.5), ("đẹp", 0.5), ("duyên", 0.5), ("thương", 0.5), ("thích", 0.5),
    ("ngon", 0.5), ("chất lượng", 0.5), ("xứng đáng", 0.5), ("đặc biệt", 0.5),
    ("sâu sắc", 0.45), ("thưởng thức", 0.5), ("trữ tình", 0.4),
    ("trân trọng", 0.4), ("chiều sâu", 0.4),
    ("love", 0.5), ("<3", 0.4), ("đáng iu", 0.5), ("đáng iu wu", 0.5), ("iu", 0.4),
]
# Deliberately NOT positive: "bình yên" (lyric line "anh chỉ mong người bình
# yên thôi" must stay NEUTRAL), "chúc" alone ("Chúc 44M viu TLƠ" is neutral —
# only "chúc mừng" is sentiment), "fan" (identity, not praise).

# Negative words — weight >= 0.5 blocks the strong-positive override.
NEGATIVE_WORDS = [
    ("tệ hại", 0.8), ("dối trá", 0.8), ("ghét", 0.7), ("thất vọng", 0.7),
    ("khó chịu", 0.7), ("vô duyên", 0.7), ("buồn", 0.6), ("tệ", 0.6),
    ("dở", 0.6), ("xấu", 0.6), ("chán", 0.6), ("bực", 0.6), ("bực bội", 0.7),
    ("tầm thường", 0.6), ("kém", 0.6), ("sai", 0.5), ("nhạt", 0.5), ("chê", 0.5),
    ("chẳng còn", 0.5), ("kinh khủng", 0.7),
]

# Negation markers that flip the NEXT sentiment phrase. Markers are accented;
# matching against the (accented) token stream is accent-insensitive via
# _char_compatible, which also rejects collisions ("chàng" never reads as the
# marker "chẳng").
PRE_NEGATION = frozenset({"không", "chẳng", "chả", "chưa", "đừng", "hông"})
NEGATION_FLIP_FACTOR = 0.8  # milder flip for "chưa" (not yet)

# "không <particle>" is an exclamation tag, not a negation ("không hà").
TAG_PARTICLES = frozenset({"ha", "a", "nha", "nhe", "thoi", "chu", "sao", "ma", "dau"})

# Intensifiers multiply the following/adjacent sentiment word. Weights stay
# modest so a single praise word plus an intensifier ("hay quá") lands around
# 0.7, not 1.0 — strong praise without overwhelming the aggregate. A strong
# positive word (weight >= STRONG_POS_MIN) still overrides to POSITIVE on
# its own, intensifiers mainly lift the magnitude so "hay vừa thôi" (~0.5,
# no "quá" adjacent, no override) stays under the conflict threshold: the
# word "không" nearby (via the include-adjacent-sentiment rule) drags it
# toward NEUTRAL instead of letting 0.5 + 0.5 = POSITIVE overwhelm.
INTENSIFIERS = {
    "quá": 1.3, "rất": 1.3, "cực": 1.3, "cực kì": 1.3, "cực kỳ": 1.3,
    "lắm": 1.3, "thật": 1.3, "siêu": 1.3, "vô cùng": 1.3, "hết sức": 1.3,
    "rất ư là": 1.5, "thật sự": 1.3, "quá trời": 1.5, "quá đất": 1.5,
    "ơi là": 1.5, "cực kỳ luôn": 1.5, "dữ luôn": 1.5,
}
MAX_EFFECTIVE = 1.0  # cap a single span's effective weight

# Entries whose plain (accent-stripped) spelling is a common DIFFERENT word, so
# they only fire on the fully-accented surface. Without this, lyric "che"
# (cover) would be read as the criticism "chê".
ACCENT_REQUIRED = frozenset({"chê"})

# Neutral / jargon / identity tokens (never sentiment, stripped before scoring).
NEUTRAL_TOKENS = frozenset({
    "viu", "views", "view", "like", "jack", "tlo", "tlơ", "đóm", "đom",
    "nàng thơ",
})
# De-accented spelling used in the same jargon list — after tokenization the
# stream keeps accents, so checking both forms catches "ơi", "rồi", "nữa"…
NEUTRAL_DEACC = frozenset({
    "luot", "xem", "cmt", "cmts", "tim", "k", "m", "tr", "th", "h", "mn",
    "oi", "nha", "nhe", "a", "a1", "thoi", "tang", "giam", "hqua", "tuan",
    "trc", "xiu", "nua", "gan", "sap", "vao", "dat", "đom đóm", "jackj97",
    "thiên lý ơi", "thiên lí ơi", "thiên lý", "thiên lí", "các đóm", "roi",
    "so",
})
# Song / film titles — no sentiment weight, but they do not block other sentiment.
SONG_TITLE_TOKENS = frozenset({
    "đứa trẻ mùa đông chí", "cuối cùng thì", "hoa hải đường", "liễu thanh yên",
    "hoa trong đá", "tam quốc diễn nghĩa", "thủy hử", "tây du ký", "hồng lâu mộng",
    "tam thái tử", "hoa tử đằng", "kim dung", "cổ long", "nằm mơ gọi tên em",
})

# Collocation guards: the exact phrase neutralizes the sentiment word inside.
COLLOCATION_GUARDS = {
    "đôi mi ai buồn", "nước ngọt", "số đẹp", "thương hiệu", "đáng thương",
    "yêu cầu", "thích hợp", "thích nghi", "tuyệt đối", "tuyệt chủng", "bình yên",
}
# "vui cửa vui nhà" = "for fun" idiom, not joy (de-accented: tokens are
# stored de-accented and neutral tokens dropped).
_VUI_IDIOM_DEACC = "vui cua vui nha"

# "nghe" is so frequent ("nghe nhạc", "nghe hay") that it is not scored alone.
_IGNORED_UNIGRAMS = {"nghe"}

STRONG_POS_MIN = 0.4   # any un-flipped positive >= this forces POSITIVE
STRONG_NEG_MIN = 0.5   # any un-flipped negative >= this blocks the override
LABEL_THRESHOLD = 0.25  # score magnitude at which we commit a label
SCORE_SNAP = 0.25       # snap the reported score to at least |this| on the label side

# Vietnamese letters, for whole-letter tokenization.
_VN_LETTERS = "a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
_TOKEN_RE = re.compile(r"[%s]+" % _VN_LETTERS, re.IGNORECASE)
_EMOJI_RE = re.compile(r"<3|[\U0001F300-\U0001FAFF☀-➿]", re.IGNORECASE)
_DIGIT_OR_MIXED_RE = re.compile(r"^\d")

# Cyberslang → canonical form (both accented and de-accented forms).
_VN_SLANG = {
    # teencode → canonical Vietnamese. Tokens map 1:1 (single-word keys only);
    # multiword slang ("đáng iu") needs no entry: "iu" → "yêu" first, then the
    # lexicon's own "đáng yêu" row matches the resulting two-word sequence.
    "iu": "yêu", "iuw": "yêu", "iuu": "yêu", "iww": "yêu", "iuuu": "yêu",
    "iuww": "yêu", "ko": "không", "khg": "không", "hok": "không",
    "hem": "không", "quas": "quá", "lun": "luôn", "xinh": "đẹp", "xink": "đẹp",
}

def _strip_diacritics(text: str) -> str:
    """NFD → drop combining marks (keeps base Latin letters)."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


# De-accented intensifier lookup (tokens are stored de-accented).
_INTENSIFIERS_DEACC: dict[str, float] = {
    _strip_diacritics(k).lower(): v for k, v in INTENSIFIERS.items()
}


def _tokens(text: str) -> list[str]:
    """Lowercase, whole-letter tokenize (accents kept), map slang, drop jargon."""
    s = _EMOJI_RE.sub(" ", text).lower()
    tokens = [_VN_SLANG.get(t, t) for t in _TOKEN_RE.findall(s)]
    out = []
    for t in tokens:
        if t in NEUTRAL_TOKENS or _strip_diacritics(t) in NEUTRAL_DEACC:
            continue
        if t not in _IGNORED_UNIGRAMS:
            out.append(t)
    return out


def _ngrams(tokens: list[str], n: int) -> list[tuple[int, tuple]]:
    return [(i, tuple(tokens[i:i + n])) for i in range(len(tokens) - n + 1)]


def _char_compatible(tok: str, key: str) -> bool:
    """True if accented token and de-accented key are the same word: the base
    letters (diacritics stripped) must equal the key exactly. "hây" matches
    key "hay"; a completely different word never does.
    """
    return _strip_diacritics(tok.lower()) == key


# Fully-accented (canonical) spellings never need a surface check: they are
# the word itself. Only the de-accented ROW KEYS that collide with a DIFFERENT
# common word license a single exact accented surface — "cưng" (praise) vs
# "cũng"/"cùng" (also/together), "giỏi" vs "giới", "chê" vs "che", and the
# two-word "thưởng thức" vs the verse "thương". Every other spelling that
# de-accents to the same key is a different word and must NOT fire.
_ACCENT_LICENSE = {
    ("cung",): {("cưng",)},
    ("gioi",): {("giỏi",)},
    ("thuong",): {("thương",)},
    ("thuong", "thuc"): {("thưởng", "thức")},
    ("che",): {("chê",)},
}


def _accent_ok(seq: tuple, key: tuple) -> bool:
    """Surface check for a ROW: the matched accented tokens must be exactly one
    of the licensed surfaces for that de-accented key (e.g. "cưng", not
    "cũng"). An unlicensed row always passes.
    """
    allowed = _ACCENT_LICENSE.get(key)
    if allowed is None:
        return True
    return tuple(s.lower() for s in seq) in allowed


def _find_phrases(tokens: list[str], phrases: list[tuple[tuple, str, float, int]], raw_low: str = "") -> list[dict]:
    """Greedy longest-first non-overlapping match; returns span dicts.

    `raw_low` is the de-accented full text used by the ACCENT_REQUIRED rule:
    an entry like "chê" only fires when the accented spelling actually appears
    somewhere (its plain reading "che" is a different word and must not be
    read as criticism).
    """
    phrases = sorted(phrases, key=lambda p: len(p[0]), reverse=True)
    used = set()
    spans = []
    for toks, raw, weight, polarity in phrases:
        n = len(toks)
        if not n:
            continue
        # Entries in ACCENT_REQUIRED ("chê") only fire when the accented
        # surface actually appears — the plain "che" reading is a different
        # word. (The _accent_ok license already covers unigrams like "chê",
        # so this also guards multi-word rows containing it.)
        if raw in ACCENT_REQUIRED and _strip_diacritics(raw) not in raw_low:
            continue  # only the literal "chê" counts, never the "che" reading
        for i, seq in _ngrams(tokens, n):
            if used.intersection(range(i, i + n)):
                continue
            if not all(_char_compatible(seq[k], toks[k]) for k in range(n)):
                continue
            # Accent license: a key that collides with a different common word
            # ("cung" → cưng vs cũng) only fires on its exact licensed surface.
            if not _accent_ok(seq, toks):
                continue
            spans.append({
                "start": i, "end": i + n - 1, "raw": raw,
                "weight": weight, "polarity": polarity, "flipped": False,
                "factor": 1.0,
            })
            used.update(range(i, i + n))
    spans.sort(key=lambda s: s["start"])
    return spans


def _apply_negation(tokens: list[str], spans: list[dict]):
    """Locally flip spans bound by a negation marker (2-token left window)."""
    for s in spans:
        for j in range(s["start"] - 1, max(-1, s["start"] - 3), -1):
            # Exact accented surface — teencode ("ko") is already normalized
            # to "không" by the slang map in _tokens, and "chàng" (verse) can
            # never read as the marker "chẳng" because the surfaces differ.
            if tokens[j] not in PRE_NEGATION:
                continue
            nxt = tokens[j + 1] if j + 1 < len(tokens) else ""
            if nxt in TAG_PARTICLES:
                break  # "không hà" etc. = exclamation tag
            s["flipped"] = True
            s["factor"] = NEGATION_FLIP_FACTOR if _strip_diacritics(tokens[j]) == "chua" else 1.0
            break


def _apply_intensifiers(tokens: list[str], spans: list[dict]):
    """Any intensifier adjacent (±1 token) boosts the span's weight."""
    for s in spans:
        for j in range(max(0, s["start"] - 1), min(len(tokens), s["end"] + 2)):
            deac = _strip_diacritics(tokens[j])
            if deac in _INTENSIFIERS_DEACC:
                s["factor"] = max(s["factor"], _INTENSIFIERS_DEACC[deac])
                break


def vn_lexicon_sentiment(text: str) -> dict:
    """Rule-based Vietnamese sentiment scorer.

    Returns the standard dict. Plain narratives, numbers, view counts, clock
    times, song titles and lyric fragments stay NEUTRAL unless a sentiment
    word fires. Short praise phrases ("Hay quá trời", "Dễ thương", "Jack cưng",
    "Nhạc thư giãn") reliably land POSITIVE; "Mưa buồn" stays NEGATIVE.
    """
    if not text or not text.strip():
        return {"score": 0.0, "label": NEU}

    tokens = _tokens(text)
    # De-accented raw text (before junk filtering) for guard lookups, so
    # "không hà", "vui cửa vui nhà", "nước ngọt" match regardless of the
    # neutral tokens dropped out of the token stream (nhà, hà, ...).
    raw_low = _strip_diacritics(text.lower())
    joined = " ".join(tokens)

    # Guards: a collocation like "nước ngọt" or "đôi mi ai buồn" appearing in
    # the text drops the sentiment word(s) inside it ("ngọt", "buồn").
    drop_words: set[str] = set()
    for guard in COLLOCATION_GUARDS:
        if _strip_diacritics(guard) in raw_low:
            drop_words.update(_strip_diacritics(guard).split())
    if _VUI_IDIOM_DEACC in raw_low:
        drop_words.add("vui")

    # Phrase rows (longest-first) plus unigram rows. Tokens are accented now,
    # so a phrase's key is its de-accented spelling; slang rows ("đáng iu")
    # were dropped from the lexicon, but the tail slang value ("iu"→yêu) still
    # normalizes the token before matching, so "đáng iuu" → "đáng yêu" cleanly.
    phrases = []
    seen_keys: set[tuple] = set()
    for w, wt in POSITIVE_WORDS + NEGATIVE_WORDS:
        if w in _IGNORED_UNIGRAMS:
            continue
        key = tuple(_strip_diacritics(w).split())
        if key in seen_keys:
            continue  # keep the first (human-ranked) entry for a collided key
        seen_keys.add(key)
        pol = 1 if (w, wt) in POSITIVE_WORDS else -1
        phrases.append((key, w, wt, pol))

    spans = [
        s for s in _find_phrases(tokens, phrases, raw_low=raw_low)
        if _strip_diacritics(s["raw"]) not in drop_words
    ]
    if not spans:
        return {"score": 0.0, "label": NEU}

    _apply_negation(tokens, spans)
    _apply_intensifiers(tokens, spans)

    pos = neg = 0.0
    strong_pos = strong_neg = False
    for s in spans:
        eff = min(s["weight"] * s["factor"], MAX_EFFECTIVE) * s["polarity"] * (-1 if s["flipped"] else 1)
        if eff > 0:
            pos += eff
        else:
            neg += -eff
        if s["polarity"] > 0 and s["weight"] >= STRONG_POS_MIN:
            strong_pos = True
        elif s["polarity"] < 0 and s["weight"] >= STRONG_NEG_MIN:
            strong_neg = True
        # A flipped STRONG word is the OPPOSITE signal: "không hay" = not good
        # counts toward NEGATIVE, "không hỏng xấu" (double negation) = not bad
        # counts toward POSITIVE. Mirrors so mixed praise ("hay vừa thôi /
        # không hay") cancels to NEUTRAL instead of forcing a label.
        if s["flipped"]:
            if s["polarity"] > 0 and s["weight"] >= STRONG_NEG_MIN:
                strong_neg = True
            elif s["polarity"] < 0 and s["weight"] >= STRONG_NEG_MIN:
                strong_pos = True

    net = pos - neg
    score = max(-1.0, min(1.0, net))

    if strong_pos and not strong_neg:
        label = POS
    elif strong_neg and not strong_pos:
        label = NEG
    elif score >= LABEL_THRESHOLD:
        label = POS
    elif score <= -LABEL_THRESHOLD:
        label = NEG
    else:
        label = NEU

    # Snap the reported score in the label direction so a POSITIVE from a weak
    # accumulation still reads confident.
    if label == POS and score < SCORE_SNAP:
        score = SCORE_SNAP
    elif label == NEG and score > -SCORE_SNAP:
        score = -SCORE_SNAP
    return {"score": round(score, 3), "label": label}


# ---------------------------------------------------------------------------
# underthesea (Vietnamese lexicon) — secondary VN fallback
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
    """Pick the right fallback for *language* (one of router constants).

    Vietnamese uses the lexicon scorer only. underthesea is deliberately NOT
    re-consulted on a neutral — on short informal comments it misfires
    ("Hay quá trời" → negative, "Jack đóng MV… trẻ" → negative), and honest
    NEUTRAL is better than a wrong strong label.
    """
    if language == VN:
        return vn_lexicon_sentiment(text)
    # EN and OTHER → VADER (English lexicon handles mixed best-effort)
    return vader_sentiment(text)
