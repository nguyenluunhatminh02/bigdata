#!/usr/bin/env python3
"""Build a NATIVE, fully-editable PowerPoint version of thuyet-trinh16.

Every slide is rebuilt with real shapes/text boxes (not screenshots), so the
user can select & edit any text in PowerPoint. Design mirrors the HTML deck:
dark Kafka-orange design system (BG #16130e, panels, brand #e8933c).

Usage:
  /home/kronosss2002/bigdata/.venv-demo/bin/python build_native_pptx.py
Output: thuyet-trinh16-native.pptx
"""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

# ---------------------------------------------------------------------------
# Design tokens (mirror deck CSS)
# ---------------------------------------------------------------------------
BG         = RGBColor(0x16, 0x13, 0x0E)
PANEL      = RGBColor(0x20, 0x1C, 0x15)
PANEL2     = RGBColor(0x2A, 0x25, 0x1B)
LINE       = RGBColor(0x3B, 0x35, 0x2A)
INK        = RGBColor(0xF2, 0xEC, 0xDF)
INK_DIM    = RGBColor(0xB6, 0xAB, 0x92)
INK_FAINT  = RGBColor(0x7F, 0x74, 0x60)
BRAND      = RGBColor(0xE8, 0x93, 0x3C)
BRAND_STR  = RGBColor(0xF2, 0xA9, 0x52)
POS        = RGBColor(0x5E, 0xC9, 0x8E)
NEG        = RGBColor(0xF0, 0x6A, 0x67)
NEU        = RGBColor(0x9A, 0xA5, 0xB3)
AMBER      = RGBColor(0xE8, 0xB6, 0x4C)
TEAL       = RGBColor(0x43, 0xB8, 0xAA)
DARK_TXT   = RGBColor(0x1A, 0x12, 0x06)

FONT = "Be Vietnam Pro"
MONO = "JetBrains Mono"

prs = Presentation()
prs.slide_width  = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
n_slides = 0
def add_slide():
    global n_slides
    s = prs.slides.add_slide(BLANK)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = BG
    n_slides += 1
    return s

def box(slide, x, y, w, h, fill=PANEL, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, line_w=0.75,
        radius=None, shadow=False):
    sp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        sp.fill.background()
    else:
        sp.fill.solid(); sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line; sp.line.width = Pt(line_w)
    if radius is not None and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        try: sp.adjustments[0] = radius
        except Exception: pass
    sp.shadow.inherit = False
    return sp

def txt(slide, x, y, w, h, runs, size=14, color=INK, bold=False, align=PP_ALIGN.LEFT,
        anchor=MSO_ANCHOR.TOP, font=FONT, line_spacing=1.0, space_after=0, wrap=True):
    """runs: str or list of paragraphs; each paragraph = str (auto-**parse**)
    or list of (text, bold, color, font) tuples."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    if isinstance(runs, str):
        runs = [runs]
    for i, para in enumerate(runs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        if space_after: p.space_after = Pt(space_after)
        # deck CSS: ul.plain b{color:var(--ink)} — bold in dim text brightens to INK
        bcolor = INK if color == INK_DIM else color
        if isinstance(para, str):
            _add_runs(p, para, size, color, bold, font, bold_color=bcolor)
        else:
            for text, b, c, f in para:
                _add_runs(p, text, size, c, b, f,
                          bold_color=INK if c == INK_DIM else c)
    return tb

def _add_runs(p, s, size, color, bold, font, bold_color=None):
    """Parse **bold** and `code` segments into runs. Handles nesting
    (**`code`**) by recursing into bold segments. bold_color = color used
    for ** segments (defaults to `color`)."""
    import re
    bc = bold_color if bold_color is not None else color
    tokens = re.split(r"(\*\*.+?\*\*|`.+?`)", s)
    for t in tokens:
        if not t: continue
        if t.startswith("**") and t.endswith("**") and len(t) >= 4:
            # recurse: inner may contain `code` spans; bold context propagates
            _add_runs(p, t[2:-2], size, bc, True, font, bold_color=bc)
            continue
        r = p.add_run()
        if t.startswith("`") and t.endswith("`") and len(t) >= 2:
            r.text = t[1:-1]
            r.font.bold = bold          # <b><code>x</code></b> stays bold
            r.font.color.rgb = BRAND
            r.font.name = MONO
        else:
            r.text = t
            r.font.bold = bold
            r.font.color.rgb = color
            r.font.name = font
        r.font.size = Pt(size)

def kicker(slide, text, x=0.7, y=0.42, w=12.0):
    """Orange pill + dot before text."""
    box(slide, x, y, 0.20, 0.20, fill=BRAND, line=None, shape=MSO_SHAPE.OVAL)
    txt(slide, x + 0.32, y - 0.02, w, 0.3, text, size=13, color=BRAND, bold=True)

def title(slide, text, x=0.7, y=0.78, w=12.0, size=30):
    txt(slide, x, y, w, 1.1, text, size=size, color=INK, bold=True)

def cap(slide, text, x=0.7, y=1.85, w=12.0):
    txt(slide, x, y, w, 0.5, text, size=12.5, color=INK_FAINT)

def card(slide, x, y, w, h, title=None, items=None, accent=None, tint=None, title_color=INK):
    """Panel card w/ optional top accent line. items = [(glyph, text) ...]"""
    box(slide, x, y, w, h, fill=PANEL if not tint else tint, line=LINE, radius=0.06)
    yy = y + 0.28
    if accent is not None:
        box(slide, x + 0.12, y + 0.12, w - 0.24, 0.045, fill=accent, line=None, shape=MSO_SHAPE.RECTANGLE)
        yy = y + 0.30
    if title:
        txt(slide, x + 0.28, yy, w - 0.56, 0.4, title, size=17, color=title_color, bold=True)
        yy += 0.5
    if items:
        txt(slide, x + 0.28, yy, w - 0.56, h - (yy - y) - 0.3, items, size=13.5, color=INK_DIM,
            line_spacing=1.12, space_after=7)
    return yy

def bullets(items):
    """Convert [(glyph, text)] -> list of rich paragraphs with glyph colored.
    Glyph uses MONO (deck: ul.plain .bullet{font-family:var(--mono)})."""
    out = []
    for glyph, text in items:
        out.append([(glyph + "  ", True, BRAND, MONO), (text, False, INK_DIM, FONT)])
    return out

def stat(slide, x, y, w, h, value, key, vcolor=BRAND):
    box(slide, x, y, w, h, fill=PANEL, line=LINE, radius=0.12)
    txt(slide, x + 0.25, y + 0.20, w - 0.5, 0.55, value, size=27, color=vcolor, bold=True)
    txt(slide, x + 0.25, y + 0.82, w - 0.5, h - 0.95, key, size=10.5, color=INK_DIM, bold=True,
        line_spacing=1.15)

def chip(slide, x, y, w, h, dot, name, meta):
    box(slide, x, y, w, h, fill=PANEL, line=LINE, radius=0.14)
    box(slide, x + 0.18, y + h/2 - 0.09, 0.18, 0.18, fill=dot, line=None, shape=MSO_SHAPE.OVAL)
    txt(slide, x + 0.45, y + 0.10, w - 0.6, 0.3, name, size=12.5, color=INK, bold=True)
    txt(slide, x + 0.45, y + 0.38, w - 0.6, 0.3, meta, size=10, color=INK_FAINT)

def arrow(slide, x, y, text="▼", size=14):
    txt(slide, x, y, 0.9, 0.35, text, size=size, color=BRAND, align=PP_ALIGN.CENTER)

# ===========================================================================
# SLIDE 1 — BÌA
# ===========================================================================
s = add_slide()
kicker(s, "Đồ án tốt nghiệp · Big Data", 4.4, 1.9, 8)
txt(s, 1.0, 2.35, 11.33, 1.7,
    [[("Hệ thống phân tích cảm xúc mạng xã hội ", True, INK, FONT),
      ("thời gian thực", True, BRAND, FONT),
      (" trên nền tảng Big Data", True, INK, FONT)]],
    size=34, align=PP_ALIGN.CENTER)
txt(s, 1.5, 4.0, 10.33, 0.5,
    "Kafka · Spark Structured Streaming · FastAPI NLP (PhoBERT / XLM-R / VADER) · Elasticsearch · React",
    size=15, color=INK_DIM, align=PP_ALIGN.CENTER)
stats = [
    ("7", "Nguồn dữ liệu đa dạng đổ về 1 topic Kafka", BRAND),
    ("5s / 2s", "Micro-batch · WebSocket push", TEAL),
    ("483 · 475", "Tests collected · passed (đo 21/09/2026)", POS),
    ("83%", "Coverage thật trên --cov=src (đo 22/09/2026)", AMBER),
]
for i, (v, k, c) in enumerate(stats):
    stat(s, 1.0 + i * 2.95, 4.85, 2.75, 1.25, v, k, c)
txt(s, 1.5, 6.45, 10.33, 0.6,
    "Triển khai compose-only trên 1 VM (từ 19/09/2026) — mọi số liệu đối chiếu được về docs/STATUS.md · docs/VERIFY-REPORT.md · mã nguồn",
    size=11.5, color=INK_FAINT, align=PP_ALIGN.CENTER)

# ===========================================================================
# SLIDE 2 — ĐẶT VẤN ĐỀ
# ===========================================================================
s = add_slide()
kicker(s, "02 · Đặt vấn đề")
title(s, "Dữ liệu mạng xã hội thô: khối lượng lớn — đa định dạng — thời gian thực")
txt(s, 0.7, 2.4, 12.0, 1.6,
    [[("1,6 ", True, BRAND, MONO), ("triệu", True, INK, FONT)],
     "dòng tweet trong dataset Sentiment140 (tệp thật trong repo, 238,8 MB) — chưa kể 20.822 bình luận tiếng Việt tự thu thập (13.036 Facebook + 7.786 thương mại điện tử)"],
    size=30, align=PP_ALIGN.CENTER)
extra = [
    ("7 nguồn", "24 feed RSS — 14 tiếng Việt + 10 quốc tế", BRAND),
    ("5 giây", "Spark micro-batch · Kafka retention 168h", TEAL),
    ("~30 phút", "Botwall chặn crawl — retry 1/50 thread", NEG),
    ("teencode", "Nhiễu thật: ko/hok/iu, không dấu, emoji, đa ngôn ngữ", AMBER),
]
for i, (v, k, c) in enumerate(extra):
    stat(s, 1.0 + i * 2.95, 4.6, 2.75, 1.3, v, k, c)
box(s, 2.2, 6.15, 9.0, 0.85, fill=None, line=BRAND, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
txt(s, 2.5, 6.32, 8.4, 0.55,
    [[("Con người không thể đọc thủ công", True, INK, FONT),
      (" — cần một pipeline tự động hóa: thu thập → làm sạch → phân tích cảm xúc → trực quan hóa, theo thời gian thực.", False, INK_DIM, FONT)]],
    size=14.5, align=PP_ALIGN.CENTER)

# ===========================================================================
# SLIDE 3 — KHUNG 4V
# ===========================================================================
s = add_slide()
kicker(s, "03 · Bản chất dữ liệu")
title(s, "4 thách thức dữ liệu mạng xã hội (khung 4V)")
cap(s, "Khung phân tích do nhóm đề xuất, dựa trên 4 chiều thách thức đo được trong dự án.")
cells = [
    ("Volume", "Khối lượng", "dataset 1,6 triệu tweet · 20.822 bình luận tiếng Việt tự thu thập · 1.218 bình luận Reddit trong benchmark", BRAND),
    ("Velocity", "Vận tốc", "Spark micro-batch 5 giây · dashboard push 2 giây · Kafka 3 partitions, retention 168h để replay", TEAL),
    ("Variety", "Đa dạng", "7 nguồn: tweet, bình luận Reddit/YouTube, bài báo, RSS — đa ngôn ngữ Việt/Anh", POS),
    ("Veracity", "Xác thực", "dữ liệu nhiễu: teencode, không dấu, botwall Datadome; bản ghi lỗi đưa vào dead-letter queue thay vì âm thầm mất", NEG),
]
for i, (num, name, desc, c) in enumerate(cells):
    x = 0.7 + i * 3.09
    card(s, x, 2.45, 2.9, 3.3, title=num, accent=c,
         items=bullets([("▸", f"{name} — {desc}")]), title_color=c)
txt(s, 0.7, 6.1, 12.0, 0.7,
    [[("Hệ quả thiết kế:", True, INK, FONT),
      (" cần kiến trúc đủ khả năng thu thập đa nguồn, xử lý theo thời gian thực, lưu trữ phân tán và chịu được dữ liệu bẩn.", False, INK_DIM, FONT)]],
    size=14, align=PP_ALIGN.CENTER)

# ===========================================================================
# SLIDE 4 — TẦNG THU THẬP
# ===========================================================================
s = add_slide()
kicker(s, "04 · Tầng thu thập")
title(s, "7 producer đổ về một topic Kafka")
chips4 = [
    ("simulated", "Sentiment140 · 1,6 triệu dòng", BRAND),
    ("reddit", "OAuth2 + crawler dual-path", NEG),
    ("youtube", "YouTube API v3", AMBER),
    ("newsapi", "NewsAPI key", POS),
    ("hackernews", "Firebase API", RGBColor(0xA7, 0x8B, 0xFA)),
    ("rss", "24 feed · poll 180s · 14 VN + 10 intl", TEAL),
    ("data_bot", "dữ liệu giả lập sự kiện", NEU),
]
for i, (n, m, d) in enumerate(chips4):
    chip(s, 0.7 + (i % 4) * 3.09, 2.35 + (i // 4) * 0.85, 2.9, 0.7, d, n, m)
card(s, 0.7, 4.15, 6.0, 2.6, title="Crawler Reddit vượt botwall — dual-path", accent=POS,
     items=bullets([
         ("✓", "**Benchmark 50/50 thread** — 4 subreddit thật, thu 1.218 bình luận"),
         ("✓", "**2 đường lấy dữ liệu:** browser DOM (mô phỏng người dùng) + fallback `urllib`"),
         ("✓", "**Botwall Datadome** — retry có backoff, 1/50 thread mất ~30 phút, kết quả vẫn hoàn thành"),
     ]))
card(s, 6.85, 4.15, 5.8, 2.6, title="Thông số Kafka", accent=BRAND,
     items=bullets([
         ("▸", "**cp-kafka:7.3.0** single broker — 3 partitions, retention 168h"),
         ("▸", "**Xác thực** SCRAM-SHA-512 + AclAuthorizer — producer/consumer quyền tối thiểu"),
         ("▸", "**Thông lượng thực đo: ~2 msg/s** với simulator — \"10K msg/s\" là mục tiêu thiết kế (benchmark thư viện client), chưa phải số đo pipeline"),
     ]))

# ===========================================================================
# SLIDE 5 — KIẾN TRÚC LAMBDA
# ===========================================================================
s = add_slide()
kicker(s, "05 · Thiết kế hệ thống")
title(s, "Kiến trúc Lambda: Speed + Batch layer trên 1 VM")
cap(s, "\"Phân tán\" ở đây là phân tán theo thành phần kiến trúc (Kafka / Spark / HDFS) — vận hành trên 1 VM duy nhất qua docker-compose, 20 service (18 chạy mặc định + 2 theo profile).")
rows = [
    ("INGESTION", [
        ("7 Producers", "script Python ngoài compose → topic social-media-topic", INK),
        ("Kafka Broker 7.3", "SCRAM-SHA-512 · 3 partitions · DLQ", BRAND),
    ]),
    ("SPEED LAYER", [
        ("Spark Streaming 3.3.0", "micro-batch 5s · validate → clean_text → Tokenizer → StopWords", POS),
        ("NLP batch qua mapInPandas", "FastAPI · batch 100 · timeout 2000ms · LRU 4096 · circuit breaker", BRAND),
        ("Dead Letter Queue", "bản ghi lỗi → topic riêng, không mất im lặng", NEG),
    ]),
    ("BATCH LAYER", [
        ("Parquet → HDFS", "cold storage · replay · training data", INK),
        ("batch_analysis + ml_train_pipeline", "phân tích hằng ngày · TF-IDF + Logistic Regression", AMBER),
    ]),
    ("SERVING", [
        ("Elasticsearch 8.12", "hot storage · upsert theo comment_id", TEAL),
        ("React Dashboard :8008", "WebSocket push 2s · bind loopback · auth bearer", AMBER),
        ("Prometheus + Grafana", "giám sát hạ tầng & cảnh báo", INK),
    ]),
]
y = 2.3
for ri, (label, items) in enumerate(rows):
    txt(s, 0.7, y + 0.12, 1.2, 0.3, label, size=10.5, color=INK_FAINT, bold=True)
    x = 2.0
    iw = (11.0 - (len(items) - 1) * 0.15) / len(items)
    for name, desc, c in items:
        card(s, x, y, iw, 0.9, title=name, items=bullets([("▸", desc)]),
             accent=c, title_color=c)
        x += iw + 0.15
    if ri < len(rows) - 1:
        arrow(s, 6.2, y + 0.98)
    y += 1.06
box(s, 0.7, 6.52, 12.0, 0.74, fill=None, line=TEAL, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
txt(s, 1.0, 6.62, 11.4, 0.55,
    [[("Hợp đồng dữ liệu đúng nghĩa:", True, INK, FONT),
      (" at-least-once + sink idempotent (ES upsert theo comment_id, Parquet theo batch) — KHÔNG phải exactly-once tuyệt đối. Quản trị bởi docs/SECURITY-CONTRACT.md + docs/VERIFY-REPORT.md.", False, INK_DIM, FONT)]],
    size=12.5)

# ===========================================================================
# SLIDE 6 — LƯU TRỮ 2 CẤP
# ===========================================================================
s = add_slide()
kicker(s, "06 · Tầng lưu trữ")
title(s, "Lưu trữ 2 cấp: HDFS (cold) + Elasticsearch (hot)")
card(s, 0.7, 2.35, 5.9, 3.6, title="Cold storage — HDFS 3.2.1", accent=TEAL, title_color=TEAL,
     items=bullets([
         ("▸", "**namenode** (9870/9000) + **datanode** (9864) — image bde2020, 2 named volumes"),
         ("▸", "**Spark ghi Parquet** (`coalesce(1)`, mode append) mỗi micro-batch 5s → `hdfs://namenode:9000/user/hadoop/reddit_data`"),
         ("▸", "**3 mục đích:** replay từ Kafka · batch analysis hằng ngày · dữ liệu huấn luyện ML"),
         ("▸", "**Checkpoint Streaming** cũng nằm trên HDFS (`…/checkpoints`, `…/dlq`) — fault-tolerance: Kafka replayable × checkpoint HDFS × sink idempotent"),
     ]))
card(s, 6.85, 2.35, 5.8, 3.6, title="Hot storage — Elasticsearch 8.12.0", accent=AMBER, title_color=AMBER,
     items=bullets([
         ("▸", "**Single-node** :9200 — index `reddit_sentiment_index`"),
         ("▸", "**Spark upsert theo `comment_id`** — sink idempotent, dữ liệu không nhân đôi khi reprocess"),
         ("▸", "**Phục vụ:** dashboard poll 2s · alerting poll 60s"),
         ("▸", "**Kafka KHÔNG phải kho lưu trữ dài hạn** — retention 168h chỉ là khung replay"),
     ]))
txt(s, 0.7, 6.2, 12.0, 0.7,
    [[("Ghi chú thiết kế:", True, INK, FONT),
      (" skeleton ban đầu đề xuất HBase — dự án không sử dụng; lưu trữ 2 cấp HDFS + ES đủ cho cả batch lẫn serving, với 9 named volumes trong compose.", False, INK_DIM, FONT)]],
    size=13)

# ===========================================================================
# SLIDE 7 — TIỀN XỬ LÝ TIẾNG VIỆT
# ===========================================================================
s = add_slide()
kicker(s, "07 · Tiền xử lý văn bản")
title(s, "Tiền xử lý tiếng Việt — 4 bước trong pipeline thật")
steps = [
    ("1", "Làm sạch & chuẩn hóa", "nlp/preprocess.py",
     "19 emoji → từ cảm xúc (😊→happy) · bỏ URL/@/# · ký tự đặc biệt → khoảng trắng (Unicode-safe) · GIỮ NGUYÊN dấu tiếng Việt · lowercase", True),
    ("2", "Dò ngôn ngữ", "language_router",
     "heuristic dấu tiếng Việt (mặc định, chạy offline; fastText lid.176 chỉ dùng nếu cài và có model) · chuẩn hóa NFD chỉ làm khóa LRU cache — \"sản phẩm\"/\"san pham\" dùng chung cache — KHÔNG đưa vào mô hình", True),
    ("3", "Tách từ", "Spark Tokenizer",
     "Tách theo khoảng trắng, KHÔNG có minLength (min_len=2 thuộc preprocess.tokenize) · KHÔNG word-segmentation tiếng Việt — PhoBERT/XLM-R tự xử lý bằng tokenizer subword", True),
    ("4", "Loại stopword", "StopWordsRemover",
     "181 từ ASCII tiếng Anh của Spark (KHÔNG kể cả http/com/reddit) · chưa có danh sách stopword tiếng Việt — hạn chế thực tế, nêu thẳng", False),
]
for i, (num, t, lib, d, done) in enumerate(steps):
    x = 0.7 + i * 3.09
    box(s, x, 2.5, 2.9, 3.35, fill=PANEL, line=LINE, radius=0.08)
    box(s, x + 2.9/2 - 0.3, 2.42, 0.6, 0.6, fill=BRAND if done else PANEL, line=BRAND, shape=MSO_SHAPE.OVAL)
    txt(s, x + 2.9/2 - 0.3, 2.52, 0.6, 0.4, num, size=16, color=DARK_TXT if done else BRAND,
        bold=True, align=PP_ALIGN.CENTER)
    txt(s, x + 0.2, 3.2, 2.5, 0.4, t, size=14, color=INK, bold=True)
    txt(s, x + 0.2, 3.6, 2.5, 0.3, lib, size=10, color=BRAND, bold=True)
    txt(s, x + 0.2, 3.95, 2.5, 1.8, d, size=10.5, color=INK_FAINT, line_spacing=1.15)
flow = [
    ("VN", "PhoBERT wonrax\n3 lớp NEG/POS/NEU", POS),
    ("EN", "XLM-R ONNX int8\nfallback VADER", BRAND),
    ("Khác", "NEUTRAL — không đoán bừa", NEG),
]
x = 1.2
for name, desc, c in flow:
    card(s, x, 6.1, 3.3, 0.95, title=name, items=bullets([("▸", desc)]), accent=c, title_color=c)
    x += 3.3 + 0.35
    if x < 12.0:
        txt(s, x - 0.35, 6.3, 0.35, 0.4, "→", size=16, color=INK_FAINT, align=PP_ALIGN.CENTER)
txt(s, 0.7, 7.1, 12.0, 0.3,
    "Teencode (ko/hok/hem→không, iu→yêu) được hiểu ở lớp dò ngôn ngữ + từ điển fallback — không ở bước làm sạch. Nguồn: nlp/preprocess.py, src/processing/spark_processor.py (dùng chung — DRY).",
    size=9.5, color=INK_FAINT)

# ===========================================================================
# SLIDE 8 — TF-IDF vs PHOBERT
# ===========================================================================
s = add_slide()
kicker(s, "08 · Trích xuất đặc trưng")
title(s, "TF-IDF (batch Spark ML) vs PhoBERT (speed layer)")
cap(s, "So sánh kiến trúc – vai trò: dự án chưa có số accuracy/F1 đo thực nào được commit, nên slide này so sánh phương pháp, không so sánh điểm số.")
card(s, 0.7, 2.4, 5.6, 3.9, title="TF-IDF + Spark ML — batch layer", accent=POS, title_color=POS,
     items=bullets([
         ("·", "HashingTF (numFeatures=10.000) / CountVectorizer (minDF=2, maxDF=0.95) + IDF"),
         ("·", "Tùy chọn ChiSqSelector (5000 features)"),
         ("·", "LogisticRegression (maxIter 50) / LinearSVC / NaiveBayes"),
         ("·", "Đánh giá accuracy split 80/20 seed 42, bài toán nhị phân POS/NEG"),
         ("·", "Nguồn: `src/processing/ml_train_pipeline.py`"),
     ]))
txt(s, 6.3, 4.0, 0.8, 0.5, "vs", size=20, color=INK_FAINT, align=PP_ALIGN.CENTER, bold=True)
card(s, 7.1, 2.4, 5.6, 3.9, title="PhoBERT — speed layer qua FastAPI", accent=POS, title_color=POS,
     items=bullets([
         ("·", "Pre-finetuned `wonrax/phobert-base-vietnamese-sentiment`"),
         ("·", "Đặc trưng subword từ tokenizer HuggingFace — không cần TF-IDF hay segmentation"),
         ("·", "XLM-R ONNX int8 cho tiếng Anh, VADER fallback"),
         ("·", "Kiểm chứng thủ công 6/6 bình luận Sơn Tùng MTP kể cả teencode — không diễn thành \"100%\""),
         ("·", "Nguồn: `nlp/model_loader.py`"),
     ]))
txt(s, 0.7, 6.5, 12.0, 0.6,
    [[("Vị trí khác nhau:", True, INK, FONT),
      (" TF-IDF + LR phục vụ batch layer (huấn luyện trên Parquet HDFS, chọn model tốt nhất lưu lên HDFS); PhoBERT / XLM-R / VADER phục vụ speed layer theo thời gian thực.", False, INK_DIM, FONT)]],
    size=13)

# ===========================================================================
# SLIDE 9 — HỆ SINH THÁI CÔNG NGHỆ (tiles)
# ===========================================================================
s = add_slide()
kicker(s, "09 · Hệ sinh thái công nghệ")
title(s, "20 service trên 1 VM: toàn bộ hệ sinh thái big data")
tiles9 = [
    ("🔁", "Kafka stack 7.3.0", "zookeeper · kafka (SCRAM-SHA-512) · schema-registry", BRAND),
    ("⚡", "Spark 3.3.0", "master :8080/7077 · worker 2GB/2 cores · submit [profile]", BRAND),
    ("🗄️", "HDFS 3.2.1", "namenode :9870/9000 · datanode :9864 · 2 volumes", POS),
    ("🔎", "Elastic 8.12.0", "elasticsearch (auth bật) · kibana · es-provision [profile]", AMBER),
    ("📈", "Monitoring", [[("Prometheus v2.51 (6 scrape job đang bật; kafka/node/spark-master/zookeeper đã comment trong prometheus.yml) · Grafana 10.4 · Alertmanager · cadvisor", False, INK_FAINT, FONT), (" · 22/09: 6/6 target UP", False, AMBER, FONT)]], TEAL),
    ("🧠", "sentiment-service", [[("FastAPI :8000 — PhoBERT / XLM-R ONNX / VADER", False, INK_FAINT, FONT), (" · 22/09: fallback NLP", False, AMBER, FONT)]], BRAND),
    ("🚨", "alerting-service", ":9101 — ngưỡng sentiment âm, webhook Slack/Discord/Telegram", NEG),
    ("📊", "React dashboard", ":8008 — bind 127.0.0.1 · auth bearer theo compose, fail-closed khi thiếu token", TEAL),
]
for i, (em, n, d, c) in enumerate(tiles9):
    x = 0.7 + (i % 4) * 3.09
    y = 2.4 + (i // 4) * 1.75
    box(s, x, y, 2.9, 1.6, fill=PANEL, line=LINE, radius=0.1)
    box(s, x + 0.12, y, 2.66, 0.05, fill=c, line=None, shape=MSO_SHAPE.RECTANGLE)
    txt(s, x + 0.2, y + 0.18, 2.5, 0.4, em, size=24, align=PP_ALIGN.CENTER)
    txt(s, x + 0.2, y + 0.62, 2.5, 0.35, n, size=13, color=INK, bold=True, align=PP_ALIGN.CENTER)
    txt(s, x + 0.2, y + 0.98, 2.5, 0.6, d, size=9.5, color=INK_FAINT, align=PP_ALIGN.CENTER, line_spacing=1.1)
txt(s, 0.7, 6.2, 12.0, 0.9,
    [[("Vận hành:", True, INK, FONT),
      (" 9 named volumes duy nhất · network bigdata_net · prod overlay: spark-worker replicas 3, restart always; 5 producers là script Python trên host, 2 (hn/rss) đã là container có restart policy + healthcheck.", False, INK_DIM, FONT)],
     [("Observability (22/09):", True, AMBER, FONT),
      (" 6 scrape job đang bật, đo live 6/6 target UP; 4 job của node-exporter · zookeeper-exporter · kafka-jmx và 1 job khác đã comment trong prometheus.yml — đây là lựa chọn cấu hình, không phải target đang hỏng.", False, INK_DIM, FONT)]],
    size=12.5)

# ===========================================================================
# SLIDE 10 — HUẤN LUYỆN MÔ HÌNH
# ===========================================================================
s = add_slide()
kicker(s, "10 · Huấn luyện mô hình")
title(s, "Pre-trained từ HuggingFace + pipeline Spark ML trên HDFS")
cap(s, "Trung thực về từ \"phân tán\": dự án KHÔNG huấn luyện phân tán trên cụm — mô hình đang phục vụ là pre-trained; job Spark ML chạy một node, thủ công.")
card(s, 0.7, 2.25, 5.9, 4.15, title="Mô hình đang phục vụ (inference)", accent=TEAL, title_color=TEAL,
     items=bullets([
         ("▸", "**VN:** `wonrax/phobert-base-vietnamese-sentiment` — pre-finetuned"),
         ("▸", "**EN:** XLM-R ONNX int8 (`nlp/models/xlmr-int8.onnx`)"),
         ("▸", "**⚠️ Hiện trạng 22/09:** `nlp/models/` chỉ có README + `finetuned/` rỗng — `xlmr-int8.onnx` CHƯA có trong repo → serving = fallback VADER/underthesea, `model_available:false`, alert `NlpModelUnavailable` firing"),
         ("▸", "**Inference thuần CPU** — CPUExecutionProvider, không cần GPU"),
         ("▸", "**~500 req/s · ~10ms** — mục tiêu thiết kế (chưa có benchmark đo con số này)"),
     ]))
card(s, 6.85, 2.25, 5.8, 4.15, title="Huấn luyện trong dự án", accent=AMBER, title_color=AMBER,
     items=bullets([
         ("▸", "**Spark ML pipeline** — job thủ công `spark-submit --master spark://localhost:7077`, đọc Parquet HDFS, chọn model theo validation accuracy, lưu lên HDFS"),
         ("▸", "**Data VN sẵn sàng:** 20.822 dòng thô → 6.186 cân bằng (2.062 POS/NEG/NEU), chia 80/20"),
         ("▸", "**Script fine-tune XLM-R ĐÃ SẴN SÀNG** — `nlp/finetune/train_sentiment.py` (HuggingFace Trainer, export ONNX int8) — thiết kế chạy trên GPU/Colab, CHƯA từng chạy (BLOCKED: no GPU, ~8h/epoch trên CPU, RAM 2.4GB)"),
         ("▸", "**Nợ kỹ thuật (22/09):** mô hình đang phục vụ trong docker là fallback NLP (engine vẫn khai 'XLM-R (ONNX) + VADER/underthesea') — số trên là mục tiêu thiết kế"),
     ]))
box(s, 0.7, 6.55, 12.0, 0.85, fill=PANEL, line=AMBER, radius=0.12)
txt(s, 0.95, 6.62, 11.5, 0.72,
    [[("Trạng thái thật — đo live 22/09 (nợ kỹ thuật): ", True, AMBER, FONT),
      ("`nlp/models/` chỉ có README + `finetuned/` rỗng → serving = fallback VADER/underthesea (`model_available:false`), alert `NlpModelUnavailable` firing. Số trên là mục tiêu thiết kế.", False, INK_DIM, FONT)]],
    size=10.5)

# ===========================================================================
# SLIDE 11 — SO SÁNH PHƯƠNG PHÁP (table)
# ===========================================================================
s = add_slide()
kicker(s, "11 · So sánh phương pháp")
title(s, "Các thuật toán & phương pháp trong hệ thống")
cap(s, "So sánh vai trò kiến trúc (ma trận 3×3 có thật trong code) — không có số accuracy/F1 đo thực nào được commit; giá trị \"0.85\" trong test là mock, không trích dẫn.")
rows11 = [
    ("HashingTF + IDF × LogisticRegression", "Huấn luyện batch — đặc trưng 10.000 chiều", "ml_train_pipeline.py", "Sẵn sàng — chạy thủ công", AMBER),
    ("CountVectorizer (minDF=2, maxDF=0.95) + IDF · HashingTF đơn (ngram 3)", "2 vectorizer thay thế trong ma trận so sánh", "ml_train_pipeline.py", "Sẵn sàng", NEU),
    ("LinearSVC · NaiveBayes (multinomial)", "Mô hình dự phòng — chọn best theo validation accuracy", "ml_train_pipeline.py", "Sẵn sàng", NEU),
    ("PhoBERT (wonrax, pre-finetuned)", "Speed layer — tiếng Việt", "nlp/model_loader.py", "Đang phục vụ · 6/6 thủ công", POS),
    ("XLM-R ONNX int8", "Speed layer — tiếng Anh", "nlp/model_loader.py", "Đang phục vụ", POS),
    ("VADER + vn_lexicon", "Fallback khi mô hình lỗi", "nlp/fallback.py", "Đang phục vụ", POS),
]
table = s.shapes.add_table(7, 4, Inches(0.7), Inches(2.35), Inches(12.0), Inches(3.4)).table
table.columns[0].width = Inches(4.1)
table.columns[1].width = Inches(3.6)
table.columns[2].width = Inches(2.6)
table.columns[3].width = Inches(1.7)
hdr = ["Phương pháp", "Vai trò", "Nguồn code", "Trạng thái"]
for j, htext in enumerate(hdr):
    c = table.cell(0, j)
    c.text = htext
    c.fill.solid(); c.fill.fore_color.rgb = PANEL2
    p = c.text_frame.paragraphs[0]; p.runs[0].font.size = Pt(11); p.runs[0].font.bold = True
    p.runs[0].font.color.rgb = INK_DIM; p.runs[0].font.name = FONT
for i, (m, r, src, st, sc) in enumerate(rows11, start=1):
    vals = [m, r, src, st]
    fonts = [FONT, FONT, MONO, FONT]
    for j, v in enumerate(vals):
        c = table.cell(i, j)
        c.text = v
        c.fill.solid()
        c.fill.fore_color.rgb = PANEL if i % 2 else PANEL
        p = c.text_frame.paragraphs[0]
        p.runs[0].font.size = Pt(11)
        p.runs[0].font.bold = (j == 0)
        p.runs[0].font.color.rgb = INK if j == 0 else INK_DIM
        p.runs[0].font.name = fonts[j]
    # status color
    c = table.cell(i, 3)
    c.text = ""
    p = c.text_frame.paragraphs[0]
    r = p.add_run(); r.text = st
    r.font.size = Pt(10); r.font.bold = True; r.font.color.rgb = sc; r.font.name = FONT
txt(s, 0.7, 6.0, 12.0, 0.9,
    [[("Đánh giá pipeline batch:", True, INK, FONT),
      (" accuracy trên split 80/20 (seed 42), bài toán nhị phân POS/NEG (bỏ NEUTRAL), ngưỡng MIN_SAMPLES = 5000; confusion matrix tính lúc chạy nhưng không persist.", False, INK_DIM, FONT)]],
    size=13)

# ===========================================================================
# SLIDE 12 — SPARK STREAMING
# ===========================================================================
s = add_slide()
kicker(s, "12 · Xử lý luồng tức thì")
title(s, "Spark Structured Streaming: micro-batch 5s, chống mất dữ liệu")
card(s, 0.7, 2.3, 3.95, 3.2, title="Micro-batch & dual-write", accent=BRAND, title_color=BRAND,
     items=bullets([
         ("▸", "**5 giây** / batch — `BATCH_INTERVAL` cấu hình được, 20 shuffle partitions, AQE bật"),
         ("▸", "**Mỗi batch ghi 2 nơi:** ES upsert theo comment_id (1000 entries / 5MB) + Parquet append HDFS"),
     ]))
card(s, 4.8, 2.3, 3.95, 3.2, title="Fault-tolerance — at-least-once", accent=TEAL, title_color=TEAL,
     items=bullets([
         ("▸", "**Checkpoint trên HDFS** (`…/checkpoints` + `…/dlq`)"),
         ("▸", "**Dead-letter queue:** bản ghi thiếu comment_id/body/created_utc → topic `dead-letter-queue`, trigger 10s, checkpoint riêng"),
         ("▸", "**`failOnDataLoss=true`** + validation `validate_kafka_offsets.py` trước khi start (WARN 100 / FAIL 10.000)"),
     ]))
card(s, 8.9, 2.3, 3.8, 3.2, title="Tích hợp NLP", accent=POS, title_color=POS,
     items=bullets([
         ("▸", "**Batch 100 record** — timeout 2000ms, LRU cache 4096, circuit breaker"),
         ("▸", "**Nạp model ấm** ở lifespan FastAPI — VN→PhoBERT / EN→XLM-R ONNX / fallback VADER–vn_lexicon"),
     ]))
txt(s, 0.7, 5.85, 12.0, 0.9,
    [[("Số thật:", True, INK, FONT),
      (" benchmark hiện có (60s) chỉ đo msg/sec Kafka→Spark→ES — con số ~10K msg/s trong tài liệu là mục tiêu thiết kế, chưa phải through-put đo được của pipeline.", False, INK_DIM, FONT)]],
    size=13)

# ===========================================================================
# SLIDE 13 — KẾT QUẢ THỰC NGHIỆM
# ===========================================================================
s = add_slide()
kicker(s, "13 · Kết quả thực nghiệm")
title(s, "Thực nghiệm trên dữ liệu thật + chất lượng hệ thống")
stats13 = [
    ("50/50", "Thread Reddit đối chiếu OK — 4 subreddit thật · 1.218 bình luận", TEAL),
    ("45,8 / 9,3 / 45,0", "%POS / %NEG / %NEU — phân bố nhãn 2.000 comment YouTube (76% VN) — KHÔNG phải accuracy", AMBER),
    ("72", "Bình luận Reddit thật chạy xuyên pipeline (3 thread demo, E2E)", POS),
    ("483 · 475", "Tests collected · passed, 8 skipped — đo 21/09/2026", BRAND),
]
for i, (v, k, c) in enumerate(stats13):
    stat(s, 0.7 + i * 3.09, 2.35, 2.9, 1.75, v, k, c)
card(s, 0.7, 4.4, 5.9, 2.5, title="Chất lượng phần mềm", accent=POS, title_color=POS,
     items=bullets([
         ("✓", "**Coverage 83%** — thật trên `--cov=src` (22/09/2026 đo lại: 475 passed/483 collected); STATUS.md 20/09 ghi 469/453/74% — ghi kèm ngày đo"),
         ("✓", "**Integration 15/15** — live dashboard → fake ES + WS round-trip; security regression 44/44"),
         ("✓", "**Frontend tối ưu:** bundle entry 586 kB → 35,4 kB"),
     ]))
card(s, 6.85, 4.4, 5.8, 2.5, title="Kiểm chứng độc lập", accent=TEAL, title_color=TEAL,
     items=bullets([
         ("✓", "**24/25 claims** của deck trước đối chiếu được với repo — 1 claim bị bác (con số \"85% coverage\") và đã sửa"),
         ("✓", "**Data VN tự thu thập:** 20.822 dòng thô → 6.186 cân bằng (2.062/lớp)"),
         ("✓", "**Botwall xử lý được:** 1/50 thread gặp Datadome, retry ~30 phút, hoàn thành"),
     ]))

# ===========================================================================
# SLIDE 14 — DASHBOARD
# ===========================================================================
s = add_slide()
kicker(s, "14 · Trực quan hóa thời gian thực")
title(s, "Dashboard: WebSocket 2 giây + cảnh báo đột biến cảm xúc")
card(s, 0.7, 2.35, 6.0, 2.1, title="Thiết kế", accent=BRAND, title_color=BRAND,
     items=bullets([
         ("▸", "**React :8008** — WS push 2s (KPI, biểu đồ, bình luận) không cần refresh; recharts, bundle 35,4 kB"),
         ("▸", "**Bảo mật:** bind 127.0.0.1, auth bearer theo compose, fail-closed khi thiếu token"),
         ("▸", "**Anomaly:** Z-score rolling window 30 mẫu, cảnh báo |z| > 2,5 (negative_spike / positive_surge)"),
     ]))
box(s, 0.7, 4.62, 6.0, 2.2, fill=None, line=BRAND, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
txt(s, 1.0, 4.8, 5.4, 0.4, "Cảnh báo đột biến", size=15, color=BRAND, bold=True)
txt(s, 1.0, 5.25, 5.4, 1.5, bullets([
    ("▸", "**alerting-service :9101** — ngưỡng 30% negative trong cửa sổ 15 phút (compose: ALERT_WINDOW=900, NEG_THRESHOLD_PCT=30; mặc định code 25%/120s)"),
    ("▸", "**Webhook** Slack / Discord / Telegram · check 60s"),
    ("▸", "**Observability:** Prometheus 6 scrape job đang bật (4 job còn lại đã comment) · Grafana provisioning · 9 alert rules (trạng thái runtime — kiểm tại /alerts)"),
]), size=12, line_spacing=1.1, space_after=6)
# placeholder cho ảnh dashboard (Ảnh nằm trong deck — dùng image nếu có file)
try:
    from PIL import Image as PILImage
    img_path = "/home/kronosss2002/bigdata/docs/presentation/dashboard-bds-thread.png"
    im = PILImage.open(img_path)
    w_ratio = im.width / im.height
    # cho vào khung 5.2 inch (chiều cao tính theo tỉ lệ)
    target_w = 5.2
    target_h = target_w / w_ratio
    if target_h > 4.3:
        target_h = 4.3
        target_w = target_h * w_ratio
    s.shapes.add_picture(img_path, Inches(7.0), Inches(2.5), width=Inches(target_w), height=Inches(target_h))
    txt(s, 7.0, 2.5 + target_h + 0.1, target_w, 0.4,
        "Bằng chứng render thật: dashboard sau demo 3 thread Reddit thật (bất động sản)",
        size=9.5, color=INK_FAINT)
except Exception as e:
    print("slide14 image skipped:", e)

# ===========================================================================
# SLIDE 15 — GIÁ TRỊ THỰC TIỄN
# ===========================================================================
s = add_slide()
kicker(s, "15 · Giá trị thực tiễn")
title(s, "Giám sát thương hiệu & cảnh báo khủng hoảng truyền thông")
card(s, 0.7, 2.35, 5.9, 3.0, title="Bài toán gốc của đồ án", accent=BRAND, title_color=BRAND,
     items=bullets([
         ("▸", "**Theo dõi & phân tích cảm xúc theo từ khóa / thương hiệu** — cho bộ phận Marketing phản ứng kịp thời (định hướng xác nhận trong git history + docs/STATUS.md)"),
         ("▸", "**Giám sát khủng hoảng PR** — anomaly |z| > 2,5 bắt spike tiêu cực; webhook khi negative > 30% / 15 phút"),
     ]))
card(s, 6.85, 2.35, 5.8, 3.0, title="Bằng chứng dữ liệu thật", accent=TEAL, title_color=TEAL,
     items=bullets([
         ("✓", "**Reddit:** 50/50 threads · 1.218 bình luận"),
         ("✓", "**YouTube:** 2.000 comment bài \"COME MY WAY\" (Sơn Tùng MTP)"),
         ("✓", "**VNews:** 14 feed báo VN + 10 quốc tế · data VN 20.822 dòng tự thu thập"),
         ("✓", "**Crawl theo yêu cầu:** 3 thread demo HTTP 200 · 72 bình luận chạy xuyên pipeline"),
     ]))
txt(s, 0.7, 5.8, 12.0, 1.0,
    [[("Điểm mạnh chứng minh được:", True, INK, FONT),
      (" khả năng vượt botwall (Datadome, retry ~30 phút) chứng tỏ pipeline đọc được dữ liệu xã hội thật kể cả khi bị chặn — yếu tố quyết định để drop \"khung 4 use-case\" không có trong repo.", False, INK_DIM, FONT)]],
    size=13)

# ===========================================================================
# SLIDE 16 — TỔNG KẾT
# ===========================================================================
s = add_slide()
kicker(s, "16 · Tổng kết")
title(s, "Kết quả đạt được, giới hạn trung thực và lộ trình")
card(s, 0.7, 2.4, 5.9, 3.4, title="Đã hoàn thành", accent=POS, title_color=POS,
     items=bullets([
         ("✓", "**Pipeline Big Data hoàn chỉnh trên 1 VM** — 7 nguồn → Kafka → Spark Streaming → NLP (PhoBERT/XLM-R/VADER) → ES + dashboard thời gian thực"),
         ("✓", "**Chất lượng:** 483 tests/475 passed/83% coverage · integration 15/15 · security regression 44/44 · P0 → 0"),
         ("✓", "**Kiểm chứng độc lập 24/25 claims** — nguyên tắc \"mọi số trên slide truy được về code/tài liệu\" giữ xuyên suốt deck"),
     ]))
card(s, 6.85, 2.4, 5.8, 3.4, title="Giới hạn — nêu thẳng", accent=NEG, title_color=NEG,
     items=bullets([
         ("○", "**Huấn luyện chưa phân tán** — job Spark ML single-node, chạy thủ công"),
         ("○", "**Fine-tune mô hình VN chờ GPU/Colab** — script sẵn sàng, chưa từng chạy"),
         ("○", "**HDFS/ES verified statically** — pass gần nhất chưa boot đủ full stack"),
         ("○", "**Throughput lớn là mục tiêu thiết kế** — ~10K msg/s · ~500 req/s chưa đo được"),
     ]))
box(s, 1.2, 6.05, 10.9, 1.1, fill=PANEL, line=BRAND, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
txt(s, 1.6, 6.22, 10.1, 0.5,
    "Hệ thống \"đủ tốt để gọi là hệ thống\" — chạy thật, đo thật, biết rõ giới hạn của mình.",
    size=16, color=INK, bold=True, align=PP_ALIGN.CENTER)
txt(s, 1.6, 6.62, 10.1, 0.4,
    "Lộ trình: fine-tune XLM-R trên Colab · benchmark throughput thực · boot full stack — mở trong repo",
    size=11, color=INK_FAINT, align=PP_ALIGN.CENTER)

OUT = "thuyet-trinh16-native.pptx"
prs.save(OUT)
print(f"OK: {OUT} — {n_slides} slides")