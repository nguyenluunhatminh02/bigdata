"""
Render a visual report (HTML + PNG charts) from a YouTube comment analysis
JSON export (produced by analyze_youtube.py --export).

Usage:
    python scripts/report_sentiment.py --input _yt_result.json --out report.html

Produces an HTML file with inline charts: overall sentiment donut, VN vs EN
bars, top comments. Zero external JS (self-contained).
"""

import argparse
import json
import os
import sys
from collections import Counter

# Force UTF-8 output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _pct(n: int, total: int) -> str:
    return f"{n / total * 100:.1f}%" if total else "0%"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="JSON from analyze_youtube --export")
    ap.add_argument("--out", default="report.html")
    args = ap.parse_args()

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    comments = data.get("comments", [])
    if not comments:
        print("No comments in input file.")
        sys.exit(1)

    total = len(comments)
    labels = Counter(c["label"] for c in comments)
    langs = Counter(c["lang"] for c in comments)
    pos = labels.get("POSITIVE", 0)
    neg = labels.get("NEGATIVE", 0)
    neu = labels.get("NEUTRAL", 0)

    # Top comments (by |score|, only real-text ones)
    ranked = sorted(comments, key=lambda c: abs(c.get("score", 0)), reverse=True)[:10]

    # Build rows for top comments
    rows = []
    for c in ranked:
        emoji = "😊" if c["label"] == "POSITIVE" else ("😡" if c["label"] == "NEGATIVE" else "😐")
        rows.append(
            f'<tr><td>{emoji}</td><td>{c["label"]}</td>'
            f'<td>{c["score"]:+.2f}</td><td class="l">{c["lang"]}</td>'
            f'<td>{c["text"][:90]}</td></tr>'
        )

    # Donut chart via inline SVG arcs (no deps)
    # Compute SVG path for each slice
    import math

    def arc(cx, cy, r, a0, a1):
        x0 = cx + r * math.cos(a0)
        y0 = cy + r * math.sin(a0)
        x1 = cx + r * math.cos(a1)
        y1 = cy + r * math.sin(a1)
        large = 1 if (a1 - a0) > math.pi else 0
        return f"M{cx} {cy} L{x0} {y0} A{r} {r} 0 {large} 1 {x1} {y1} Z"

    cx, cy, r = 120, 120, 90
    slices = [(pos, "#22c55e"), (neg, "#ef4444"), (neu, "#eab308")]
    a = -math.pi / 2
    paths = []
    for n, color in slices:
        if n <= 0:
            continue
        frac = n / max(total, 1)
        a1 = a + frac * 2 * math.pi
        paths.append(f'<path d="{arc(cx, cy, r, a, a1)}" fill="{color}"/>')
        a = a1
    svg = (
        f'<svg viewBox="0 0 240 240" width="260" height="260">'
        + "".join(paths)
        + f'<text x="120" y="115" text-anchor="middle" font-size="22" font-weight="bold">{total}</text>'
        + f'<text x="120" y="140" text-anchor="middle" font-size="12" fill="#666">comments</text>'
        + "</svg>"
    )

    # Bar chart VN vs EN (inline SVG)
    max_lang = max(langs.get("vi", 0), langs.get("en", 0), 1)
    def bar_row(label, count, color):
        w = int(count / max_lang * 200)
        return (
            f'<div class="bar-row"><span class="bar-label">{label}</span>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{w}px;background:{color}"></div></div>'
            f'<span class="bar-count">{count} ({_pct(count, total)})</span></div>'
        )

    html = f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><title>Sentiment Report</title>
<style>
  body {{ font-family: Segoe UI, sans-serif; margin: 30px auto; max-width: 860px; color: #222; }}
  h1 {{ font-size: 22px; border-bottom: 2px solid #eee; padding-bottom: 10px; }}
  .grid {{ display: flex; gap: 30px; flex-wrap: wrap; align-items: center; }}
  .card {{ background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 12px; padding: 16px 20px; }}
  .stat {{ font-size: 18px; font-weight: 600; }}
  .pos {{ color: #16a34a; }} .neg {{ color: #dc2626; }} .neu {{ color: #ca8a04; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 10px; font-size: 13px; }}
  th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid #eee; }}
  th {{ background: #f3f4f6; }}
  .l {{ color: #6b7280; font-size: 11px; }}
  .bar-row {{ display: flex; align-items: center; gap: 10px; margin: 6px 0; }}
  .bar-label {{ width: 80px; }}
  .bar-track {{ flex: 1; background: #e5e7eb; height: 18px; border-radius: 4px; max-width: 300px; }}
  .bar-fill {{ height: 18px; border-radius: 4px; }}
  .bar-count {{ font-size: 12px; color: #555; }}
</style></head><body>
<h1>📊 Báo cáo cảm xúc YouTube comments</h1>
<div class="grid">
  <div class="card">{svg}</div>
  <div>
    <div class="stat pos">😊 Tích cực: {pos} ({_pct(pos, total)})</div>
    <div class="stat neg">😡 Tiêu cực: {neg} ({_pct(neg, total)})</div>
    <div class="stat neu">😐 Trung lập: {neu} ({_pct(neu, total)})</div>
    <div style="margin-top:14px;font-size:14px;color:#444">
      🌏 Ngôn ngữ:<br>
      {bar_row("Tiếng Việt", langs.get("vi", 0), "#2563eb")}
      {bar_row("Tiếng Anh", langs.get("en", 0), "#7c3aed")}
    </div>
  </div>
</div>
<h2>🏆 Top comments</h2>
<table><tr><th></th><th>Label</th><th>Score</th><th>Lang</th><th>Comment</th></tr>
{''.join(rows)}
</table>
</body></html>"""

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ Report written to {args.out}")
    print(f"   Total: {total} | POS {_pct(pos, total)} | NEG {_pct(neg, total)} | NEU {_pct(neu, total)}")


if __name__ == "__main__":
    main()
