"""
Chatbot Query Engine — pattern-based conversational interface for the
real-time sentiment dashboard + crawl commands.

Architecture:
    Chat message → Intent Classifier → Entity Extractor → Handler → Response

Design:
    - No circular imports: handlers receive dependencies via params dict
    - 0 external AI dependencies: pure keyword matching + ES aggregations
    - Extensible: add new (intent_name, keywords, handler) to _get_intents()
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

IntentHandler = Callable[[dict], str]

# =============================================================================
# Intent Definitions
# =============================================================================


def _get_handlers() -> list[tuple[str, list[str], IntentHandler]]:
    """Return (intent_name, keywords, handler) tuples.

    Handlers receive a dict with keys matching the available function map
    passed to :func:`process_message`. Known keys:
        text, range_key, keyword, sentiment, intent_name
        stats_fn, trend_fn, comments_fn, anomaly_fn, health_fn
        crawl_fn (optional, added when crawl helpers are injected)
    """
    # ── Helper utilities ────────────────────────────────────────────────────

    def _get_time_label(r: str) -> str:
        labels = {"1m": "1 phút qua", "5m": "5 phút qua", "15m": "15 phút qua",
                  "1h": "1 giờ qua", "24h": "24 giờ qua", "all": "tất cả"}
        return labels.get(r, r)

    def _fmt_pct(n: float, d: float) -> str:
        return f"{n / max(d, 1) * 100:.1f}%"

    def _trend_direction(current: list) -> str:
        if len(current) < 2:
            return ""
        scores = [p.get("avg_score", 0) or 0 for p in current[-5:]]
        if len(scores) >= 2:
            trend = scores[-1] - scores[0]
            if trend > 0.05:
                return f"🚀 Đang tăng ({trend:+.2f})"
            if trend < -0.05:
                return f"📉 Đang giảm ({trend:+.2f})"
        return "➡️ Ổn định"

    # ── Handlers ────────────────────────────────────────────────────────────

    def _greeting(p: dict) -> str:
        return (
            "👋 Xin chào! Mình là bot phân tích cảm xúc.\n"
            "Hãy hỏi mình bất cứ điều gì về dữ liệu!\n\n"
            "💡 Gõ **help** để xem câu hỏi gợi ý.\n"
            "🕸️ Gõ **crawl** để biết cách crawl dữ liệu."
        )

    def _help(p: dict) -> str:
        return (
            "🤖 **Mình có thể giúp gì?**\n\n"
            "📊 **Sentiment:**\n"
            '• "sentiment hôm nay thế nào?"\n'
            '• "tình hình cảm xúc"\n\n'
            "📈 **Xu hướng:**\n"
            '• "xu hướng 1h qua"\n'
            '• "có biến động gì không?"\n\n'
            "🔍 **Tìm kiếm:**\n"
            '• "tìm comment về AI"\n'
            '• "bài viết nói về Bitcoin"\n\n'
            "⚠️ **Bất thường:**\n"
            '• "có anomaly gì không?"\n\n'
            "🏆 **Top nguồn:**\n"
            '• "nguồn nào nhiều nhất?"\n\n'
            "🕸️ **Crawl web:**\n"
            '• "crawl AI"\n'
            '• "crawl Bitcoin 10 bài"\n'
            '• "scrape https://..."\n'
            '• "crawl thế nào?" — xem trạng thái'
        )

    def _sentiment_summary(p: dict) -> str:
        rk = p["range_key"]
        s = p["stats_fn"](rk)
        if not s or s.get("total", 0) == 0:
            return f"📭 Chưa có dữ liệu trong {_get_time_label(rk)}."

        t = s["total"]
        pos, neg, neu = s.get("positive", 0), s.get("negative", 0), s.get("neutral", 0)
        avg = s.get("avg_score", 0)
        subs = s.get("subreddits", {})

        direction = _trend_direction(p["trend_fn"](rk))
        top_source = max(subs, key=subs.get) if subs else "N/A"

        return (
            f"📊 **Sentiment Summary ({_get_time_label(rk)})**\n"
            f"Phân tích {t:,} comments từ {len(subs)} nguồn:\n\n"
            f"• 😊 Positive: {_fmt_pct(pos, t)} ({pos:,})\n"
            f"• 😡 Negative: {_fmt_pct(neg, t)} ({neg:,})\n"
            f"• 😶 Neutral:  {_fmt_pct(neu, t)} ({neu:,})\n"
            f"• 📈 Avg Score: **{avg:+.4f}**\n\n"
            f"{direction}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🏆 **{top_source}** ({subs.get(top_source, 0):,})"
        )

    def _trend(p: dict) -> str:
        rk = p["range_key"]
        td = p["trend_fn"](rk)
        s = p["stats_fn"](rk)

        if not td:
            return f"📭 Chưa đủ dữ liệu xu hướng trong {_get_time_label(rk)}."

        direction = _trend_direction(td)
        recent = td[-3:] if len(td) >= 3 else td
        lines = []
        for pt in recent:
            ts = pt.get("timestamp", "")[11:19] if pt.get("timestamp") else "?"
            score = pt.get("avg_score", 0) or 0
            emoji = "😊" if score >= 0.05 else ("😡" if score <= -0.05 else "😶")
            pc, nc = pt.get("positive", 0), pt.get("negative", 0)
            lines.append(f"  • {ts} {emoji} {score:+.3f} (P:{pc} N:{nc})")

        points = "\n".join(lines)
        anomaly = ""
        if s:
            a = p["anomaly_fn"](s)
            if a:
                anomaly = f"\n\n⚠️ {a.get('message', '')} (z={a.get('zscore', 0):.1f})"

        return (
            f"📈 **Xu hướng {_get_time_label(rk)}**\n{direction}\n\n"
            f"{len(td)} điểm dữ liệu:\n{points}{anomaly}"
        )

    def _comment_search(p: dict) -> str:
        rk, kw, sent = p["range_key"], p["keyword"], p["sentiment"]
        if not kw:
            return "🔍 Bạn muốn tìm về gì? VD: `tìm comment về AI`"

        comments = p["comments_fn"](limit=5, sentiment=sent or "all", keyword=kw)
        if not comments:
            return f"🔍 Không tìm thấy comments về _{kw}_ trong {_get_time_label(rk)}."

        lines = [f"🔍 **{len(comments)} comments về \"{kw}\"**\n━━━━━━━━━━━━━━━━━━"]
        for i, c in enumerate(comments, 1):
            body = (c.get("body", "") or "")[:80].replace("\n", " ")
            label = c.get("sentiment_label", "?")
            score = c.get("sentiment_score", 0)
            emoji = "😊" if label == "POSITIVE" else ("😡" if label == "NEGATIVE" else "😶")
            author = (c.get("author", "?") or "?")[:15]
            lines.append(f"{i}. @{author}: \"{body}\" → {emoji} {label} ({score:+.2f})")

        return "\n".join(lines)

    def _anomaly(p: dict) -> str:
        rk, s = p["range_key"], p["stats_fn"](p["range_key"])
        if not s or s.get("total", 0) == 0:
            return f"📭 Không có dữ liệu trong {_get_time_label(rk)}."

        a = p["anomaly_fn"](s)
        if not a:
            neg, t = s.get("negative", 0), s["total"]
            return (
                f"✅ **Không phát hiện bất thường** ({_get_time_label(rk)})\n"
                f"  • Negative rate: {neg/max(t,1)*100:.1f}% ({neg:,}/{t:,})\n"
                f"  • Mọi thứ trong kiểm soát 👍"
            )

        return (
            f"⚠️ **Phát hiện bất thường!**\n"
            f"  • Type: {a.get('type', '?')}\n"
            f"  • Z-score: **{a.get('zscore', 0):.2f}**\n"
            f"  • Negative ratio: {a.get('neg_ratio', 0):.1%}\n"
            f"  • {a.get('message', '')}"
        )

    def _top_sources(p: dict) -> str:
        s = p["stats_fn"](p["range_key"])
        if not s or not s.get("subreddits"):
            return f"📭 Chưa có dữ liệu nguồn."

        subs = s["subreddits"]
        total = s.get("total", 0)
        sorted_subs = sorted(subs.items(), key=lambda x: x[1], reverse=True)

        lines = [f"🏆 **Top nguồn dữ liệu** ({_get_time_label(p['range_key'])})\n"]
        for i, (name, count) in enumerate(sorted_subs[:10], 1):
            pct = count / max(total, 1) * 100
            bar = "█" * int(pct / 5) + "░" * max(0, 20 - int(pct / 5))
            medal = "🥇" if i == 1 else ("🥈" if i == 2 else ("🥉" if i == 3 else f"  {i}."))
            lines.append(f"{medal} **{name}** {bar} {pct:.1f}% ({count:,})")

        return "\n".join(lines)

    def _comparison(p: dict) -> str:
        kw = p["keyword"]
        if not kw or not re.search(r"\s+vs\s+", kw, re.I):
            return _comment_search(p)

        parts = re.split(r"\s+vs\s+", kw, maxsplit=1, flags=re.I)
        if len(parts) < 2:
            return _comment_search(p)

        kw1, kw2 = parts[0].strip(), parts[1].strip()
        s1 = p["stats_fn"](p["range_key"], keyword=kw1)
        s2 = p["stats_fn"](p["range_key"], keyword=kw2)

        if not s1 or not s2:
            return f"📭 Không đủ dữ liệu để so sánh."

        t1, t2 = max(s1["total"], 1), max(s2["total"], 1)
        return (
            f"📊 **So sánh: _{kw1}_ vs _{kw2}_**\n\n"
            f"**{kw1}** ({s1['total']:,} mentions):\n"
            f"  😊 {s1['positive']/t1*100:.1f}%  😡 {s1['negative']/t1*100:.1f}%\n"
            f"  Avg: {s1.get('avg_score', 0):+.3f}\n\n"
            f"**{kw2}** ({s2['total']:,} mentions):\n"
            f"  😊 {s2['positive']/t2*100:.1f}%  😡 {s2['negative']/t2*100:.1f}%\n"
            f"  Avg: {s2.get('avg_score', 0):+.3f}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🏆 **{kw1 if s1.get('avg_score',0) > s2.get('avg_score',0) else kw2}** "
            f"tích cực hơn!"
        )

    def _unknown(p: dict) -> str:
        return (
            "🤔 Mình chưa hiểu câu hỏi.\n"
            "Gõ **help** để xem gợi ý, hoặc **crawl** để crawl dữ liệu."
        )

    # ── Intent registry ─────────────────────────────────────────────────────
    # fmt: off
    return [
        ("greeting",         ["hello", "chaò", "chao", "xin chào", "xin chao", "hey", "hí", "hi"], _greeting),
        ("help",             ["help", "có thể", "co the", "hướng dẫn", "huong dan", "giúp", "giup", "?", "what", "làm được gì", "lam duoc gi"], _help),
        ("sentiment_summary", ["sentiment", "cảm xúc", "cam xuc", "tình hình", "tinh hinh", "summary", "overview", "tổng quan", "tong quan", "phân tích", "phan tich", "overall", "chung"], _sentiment_summary),
        ("trend",            ["xu hướng", "xu huong", "trend", "thay đổi", "thay doi", "change", "biến động", "bien dong", "fluctuation", "tăng", "tang", "giảm", "giam"], _trend),
        ("comment_search",   ["tìm", "tim", "search", "comment", "bài viết", "bai viet", "nói về", "noi ve", "ve", "find", "mention", "đề cập", "de cap"], _comment_search),
        ("anomaly",          ["anomaly", "bất thường", "bat thuong", "spike", "lạ", "la", "alert", "cảnh báo", "canh bao", "dị thường", "di thuong"], _anomaly),
        ("top_sources",      ["nguồn", "nguon", "source", "top", "subreddit", "nhiều nhất", "nhieu nhat", "phân bố", "phan bo", "phân phối", "phan phoi"], _top_sources),
        ("comparison",       ["so sánh", "so sanh", "compare", "vs"], _comparison),
        ("unknown",          [], _unknown),
    ]
    # fmt: on


# =============================================================================
# Entity Extractors
# =============================================================================


def extract_range_key(msg: str) -> str:
    ranges = {
        r"\b15\s?ph[úù]t\b|\b15\s?phut\b|\b15p\b": "15m",
        r"\b5\s?ph[úù]t\b|\b5\s?phut\b|\b5p\b": "5m",
        r"\b1\s?ph[úù]t\b|\b1\s?phut\b|\b1p\b|\bph[úù]t\b|\bphut\b": "1m",
        r"\b1\s?tiếng\b|\b1\s?tieng\b|\b1\s?giờ\b|\b1\s?gio\b|\b1h\b": "1h",
        r"\b24h\b|\bh[ôô]m nay\b|\bhom nay\b|\bh[ôô]m qua\b|\bhom qua\b|\btoday\b": "24h",
        r"\btuần\b|\btuan\b|\bweek\b|\btháng\b|\bthang\b|\bmonth\b|\btất cả\b|\btat ca\b|\ball\b": "all",
    }
    for pattern, value in ranges.items():
        if re.search(pattern, msg.lower()):
            return value
    return "1h"


def extract_keyword(msg: str) -> str:
    # Support both accented and ASCII-only Vietnamese
    triggers = r"(?:về|ve|nói về|noi ve|tim|tìm|search|find|của|cua)\s+"
    m = re.search(triggers + r"['\"]?(.+?)['\"]?(?:\?|$|\s+(?:trong|với|so sánh|voi))", msg, re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"['\"](.+?)['\"]", msg)
    if m:
        return m.group(1).strip()
    return ""


def extract_sentiment_label(msg: str) -> str | None:
    pos = re.search(r"(?:positive|tích cực|tich cuc|tốt|tot|vui|hay)", msg, re.I)
    neg = re.search(r"(?:negative|tiêu cực|tieu cuc|xấu|xau|buồn|buon|tệ|te)", msg, re.I)
    if pos and not neg:
        return "POSITIVE"
    if neg and not pos:
        return "NEGATIVE"
    return None


# =============================================================================
# Public API
# =============================================================================


def process_message(text: str, **deps: Any) -> str:
    """Main entry point: take a user message, return bot response.

    Pass dependencies for chat queries via keyword arguments:
        stats_fn, trend_fn, comments_fn, anomaly_fn, health_fn

    WebSocket handler should pass these when calling this function.
    If a crawl command is detected, *crawl_fn* is called instead.
    """
    if not text or not text.strip():
        return "🤖 Mình nghe rõ mà! Bạn muốn hỏi gì?"

    msg = text.strip()

    # ── Check if it's a crawl command first ─────────────────────────────
    crawl_fn = deps.get("crawl_fn")
    if crawl_fn and _is_crawl_command(msg):
        result = crawl_fn(msg)
        # crawl_fn returns dict with "text", "type", etc.
        # We extract text; the server handles async dispatch
        return result["text"] if result.get("text") else None

    # ── Classify intent ────────────────────────────────────────────
    handlers = _get_handlers()
    # score = (count of matched keywords, longest matched keyword length).
    # On ties, prefer the more specific (longer) keyword: e.g. "anomaly"
    # beats "?" for "có anomaly gì không?".
    scored: list[tuple[str, int, int, IntentHandler]] = []

    msg_lower = msg.lower()
    for name, keywords, handler in handlers:
        hits = [kw for kw in keywords if kw in msg_lower]
        if hits:
            scored.append((name, len(hits), max(len(k) for k in hits), handler))

    scored.sort(key=lambda x: (x[1], x[2]), reverse=True)
    best = scored[0] if scored else ("unknown", 0, 0, None)

    # ── Extract entities ────────────────────────────────────────────
    params: dict[str, Any] = {
        "text": msg,
        "range_key": extract_range_key(msg),
        "keyword": extract_keyword(msg),
        "sentiment": extract_sentiment_label(msg),
        "intent_name": best[0],
    }
    params.update(deps)  # stats_fn, trend_fn, etc.

    # ── Execute handler ─────────────────────────────────────────────
    handler = best[3]
    if handler is None:
        # Fallback: use the explicitly-registered unknown handler
        handler = next(h for n, k, h in _get_handlers() if n == "unknown")

    return handler(params)


def _is_crawl_command(text: str) -> bool:
    """Check if text looks like a crawl/scrape command."""
    text_lower = text.lower().strip()
    return bool(
        re.match(r"(?:crawl|scrape)\s", text_lower, re.I)
        or re.search(r"crawl", text_lower)
        or text_lower.startswith("/crawl")
        or text_lower.startswith("/scrape")
    )
