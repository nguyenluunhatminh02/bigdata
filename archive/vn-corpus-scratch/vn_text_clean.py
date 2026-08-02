"""
Vietnamese text cleaning shared by the 10GB corpus pipeline (crawler +
public-corpus downloader). Output is a clean, training-ready text corpus.

Cleaning steps (idempotent, deterministic):
    * Unicode NFC normalization (canonical Vietnamese diacritics)
    * HTML entity unescaping + tag stripping (residual HTML)
    * URL / email removal
    * Common noise patterns (paywall boilerplate, "Trang chủ" crumbs)
    * Whitespace collapse + strip

Deliberately does NOT lowercase or strip punctuation — sentiment models
(XLM-R, PhoBERT) benefit from full sentences and original case.

Usage:
    from vn_text_clean import clean_vn_text
    cleaned = clean_vn_text(raw_text)
"""

from __future__ import annotations

import html
import re
import unicodedata

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\u00a0\u2007\u202f]+")
_NL_RE = re.compile(r"\n{3,}")

# Very common Vietnamese news-page boilerplate fragments (lowercased match)
_NOISE_PATTERNS = (
    re.compile(r"\bxem thêm[:\s].*", re.IGNORECASE),
    re.compile(r"^\s*(?:đọc thêm|tin liên quan|bài viết liên quan)[:\s].*$", re.IGNORECASE),
    re.compile(r"^\s*(?:trang chủ|theo dõi)\s+[^.]*$", re.IGNORECASE),
    re.compile(r"^\s*(?:dự án|nội dung)\s+liên quan[:\s].*$", re.IGNORECASE),
)


def clean_vn_text(text: str) -> str:
    """Normalize *text* into clean, training-ready Vietnamese."""
    if not text:
        return ""
    out = unicodedata.normalize("NFC", text)
    out = html.unescape(out)
    out = _TAG_RE.sub(" ", out)
    out = _URL_RE.sub(" ", out)
    out = _EMAIL_RE.sub(" ", out)
    for pattern in _NOISE_PATTERNS:
        out = pattern.sub(" ", out)
    out = out.replace("\u00ad", "")          # soft hyphens
    out = _NL_RE.sub("\n\n", out)
    lines = [line.strip() for line in out.splitlines()]
    out = "\n".join(line for line in lines if line)
    out = _WS_RE.sub(" ", out)
    return out.strip()
