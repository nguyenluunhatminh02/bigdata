#!/usr/bin/env python3
"""Sinh báo cáo DOCX đồ án tốt nghiệp — Big Data Sentiment Analysis Platform.

Usage:  .venv-demo/bin/python3 docs/report/generate_report.py
Output: docs/report/Bao-cao-do-an-Phan-tich-cam-xuc-thoi-gian-thuc.docx
"""

from __future__ import annotations

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

from datetime import datetime as docx_datetime
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
OUT = os.path.join(HERE, "Bao-cao-do-an-Phan-tich-cam-xuc-thoi-gian-thuc.docx")
os.makedirs(ASSETS, exist_ok=True)

# ── Palette ────────────────────────────────────────────────────────────────
NAVY = RGBColor(0x1F, 0x38, 0x64)
NAVY_HEX = "1F3864"
BLUE = RGBColor(0x2E, 0x54, 0x96)
ACCENT = RGBColor(0xC5, 0x50, 0x10)          # burnt orange accent
ACCENT_HEX = "C55010"
GRAY = RGBColor(0x59, 0x59, 0x59)
LIGHT = "D9E2F3"                              # light blue fill
LIGHTER = "EDF2FA"
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

BODY_FONT = "Times New Roman"
HEAD_FONT = "Arial"


# ── Low-level helpers ──────────────────────────────────────────────────────

def _rfonts(run, ascii_font, ea_font=None):
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.append(rf)
    rf.set(qn("w:ascii"), ascii_font)
    rf.set(qn("w:hAnsi"), ascii_font)
    rf.set(qn("w:cs"), ea_font or ascii_font)
    rf.set(qn("w:eastAsia"), ea_font or ascii_font)
    return rf


def style_run(run, *, font=BODY_FONT, size=13, bold=False, italic=False,
              color=None, caps=False, spacing=None):
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    if color is not None:
        run.font.color.rgb = color
    if caps:
        run.font.all_caps = True
    _rfonts(run, font)
    if spacing is not None:
        rpr = run._element.get_or_add_rPr()
        sp = OxmlElement("w:spacing")
        sp.set(qn("w:val"), str(int(spacing * 20)))  # twips
        rpr.append(sp)
    return run


def shade(cell, hex_fill):
    """Apply w:shd fill to a table cell."""
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)
    return tcPr


def cell_borders(cell, *, top=None, bottom=None, left=None, right=None):
    tcPr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for name, spec in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        if spec is None:
            continue
        sz, color = spec
        e = OxmlElement(f"w:{name}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), str(sz))
        e.set(qn("w:color"), color)
        borders.append(e)
    tcPr.append(borders)


def set_cell_margins(cell, top=60, bottom=60, left=100, right=100):
    tcPr = cell._tc.get_or_add_tcPr()
    mar = OxmlElement("w:tcMar")
    for name, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        e = OxmlElement(f"w:{name}")
        e.set(qn("w:w"), str(v))
        e.set(qn("w:type"), "dxa")
        mar.append(e)
    tcPr.append(mar)


def para_border(p, *, bottom=None, top=None, left=None):
    pPr = p._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    for name, spec in (("top", top), ("bottom", bottom), ("left", left)):
        if spec is None:
            continue
        sz, color = spec
        e = OxmlElement(f"w:{name}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), str(sz))
        e.set(qn("w:space"), "4")
        e.set(qn("w:color"), color)
        pbdr.append(e)
    pPr.append(pbdr)


def keep_with_next(p):
    pPr = p._p.get_or_add_pPr()
    e = OxmlElement("w:keepNext")
    pPr.append(e)


def no_split_row(row):
    trPr = row._tr.get_or_add_trPr()
    e = OxmlElement("w:cantSplit")
    trPr.append(e)


def header_row_repeat(row):
    trPr = row._tr.get_or_add_trPr()
    e = OxmlElement("w:tblHeader")
    e.set(qn("w:val"), "true")
    trPr.append(e)


def field(run, instr):
    """Append a Word field instruction to a run."""
    r = run._r
    fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), "begin")
    it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = instr
    fc2 = OxmlElement("w:fldChar"); fc2.set(qn("w:fldCharType"), "end")
    r.append(fc); r.append(it); r.append(fc2)


# ── Document-level helpers ─────────────────────────────────────────────────

def setup_styles(doc):
    st = doc.styles["Normal"]
    st.font.name = BODY_FONT
    st.font.size = Pt(13)
    rpr = st.element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.append(rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), BODY_FONT)
    pf = st.paragraph_format
    pf.space_after = Pt(6)
    pf.line_spacing = 1.25

    specs = {
        "Heading 1": (17, NAVY, 18, 8),
        "Heading 2": (14.5, BLUE, 14, 5),
        "Heading 3": (13, NAVY, 10, 4),
    }
    for name, (size, color, before, after) in specs.items():
        s = doc.styles[name]
        s.font.name = HEAD_FONT
        s.font.size = Pt(size)
        s.font.bold = True
        s.font.color.rgb = color
        s.paragraph_format.space_before = Pt(before)
        s.paragraph_format.space_after = Pt(after)
        s.paragraph_format.keep_with_next = True
        rpr = s.element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts"); rpr.append(rf)
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rf.set(qn(a), HEAD_FONT)


def setup_page(doc):
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin, sec.bottom_margin = Cm(2.2), Cm(2.0)
    sec.left_margin, sec.right_margin = Cm(3.0), Cm(2.5)
    return sec


def add_footer_pagenum(section, label_right="Trang "):
    footer = section.footer
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.clear()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para_border(p, top=(4, NAVY_HEX))
    p.paragraph_format.space_before = Pt(4)
    r1 = p.add_run(label_right)
    style_run(r1, size=10.5, color=GRAY, font=BODY_FONT)
    r2 = p.add_run()
    style_run(r2, size=10.5, color=GRAY, font=BODY_FONT)
    # PAGE field: begin(dirty) → instrText → separate → cached result → end,
    # so Word shows a number immediately and refreshes it on update.
    r = r2._r
    fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), "begin"); fc.set(qn("w:dirty"), "true")
    it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = " PAGE "
    sep = OxmlElement("w:fldChar"); sep.set(qn("w:fldCharType"), "separate")
    res = OxmlElement("w:t"); res.text = "1"
    end = OxmlElement("w:fldChar"); end.set(qn("w:fldCharType"), "end")
    r.append(fc); r.append(it); r.append(sep); r.append(res); r.append(end)


def add_header(section, text):
    hdr = section.header
    hdr.is_linked_to_previous = False
    p = hdr.paragraphs[0] if hdr.paragraphs else hdr.add_paragraph()
    p.clear()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para_border(p, bottom=(4, NAVY_HEX))
    r = p.add_run(text)
    style_run(r, size=10, color=GRAY, font=BODY_FONT, italic=True)


# ── Content builders ───────────────────────────────────────────────────────

def h1(doc, text):
    p = doc.add_heading(text, level=1)
    para_border(p, bottom=(12, NAVY_HEX))
    return p


def h2(doc, text):
    return doc.add_heading(text, level=2)


def body(doc, text, *, align=WD_ALIGN_PARAGRAPH.JUSTIFY, first_indent=True,
         space_after=6, bold=False, size=13):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    if first_indent:
        p.paragraph_format.first_line_indent = Cm(1.25)
    r = p.add_run(text)
    style_run(r, size=size, bold=bold)
    return p


def bullet(doc, text, *, bold_prefix=None, level=0, size=13):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.left_indent = Cm(0.75 + 0.6 * level)
    p.paragraph_format.space_after = Pt(3)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if bold_prefix:
        style_run(p.add_run(bold_prefix), size=size, bold=True)
    style_run(p.add_run(text), size=size)
    return p


def numbered(doc, text, *, bold_prefix=None, size=13):
    p = doc.add_paragraph(style="List Number")
    p.paragraph_format.left_indent = Cm(0.75)
    p.paragraph_format.space_after = Pt(3)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if bold_prefix:
        style_run(p.add_run(bold_prefix), size=size, bold=True)
    style_run(p.add_run(text), size=size)
    return p


def caption(doc, text, *, above=False):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(2 if not above else 8)
    p.paragraph_format.space_after = Pt(8 if not above else 2)
    r = p.add_run(text)
    style_run(r, size=11, italic=True, color=GRAY, font=BODY_FONT)
    if above:
        keep_with_next(p)
    return p


def add_image(doc, path, *, width_cm=15.0):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(path, width=Cm(width_cm))
    keep_with_next(p)
    return p


def table(doc, headers, rows, *, widths=None, zebra=True, align_center_cols=None,
          header_fill=NAVY_HEX, font_size=11.5):
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    align_center_cols = align_center_cols or set()

    hdr = t.rows[0]
    header_row_repeat(hdr)
    no_split_row(hdr)
    for i, htext in enumerate(headers):
        c = hdr.cells[i]
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        shade(c, header_fill)
        set_cell_margins(c)
        cell_borders(c, top=(8, header_fill), bottom=(8, header_fill),
                     left=(8, header_fill), right=(8, header_fill))
        p = c.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        style_run(p.add_run(htext), size=font_size, bold=True, color=WHITE, font=HEAD_FONT)

    for ri, row in enumerate(rows):
        tr = t.add_row()
        no_split_row(tr)
        fill = LIGHTER if (zebra and ri % 2 == 1) else None
        for i, val in enumerate(row):
            c = tr.cells[i]
            c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if fill:
                shade(c, fill)
            set_cell_margins(c)
            cell_borders(c, top=(4, "B4C6E7"), bottom=(4, "B4C6E7"),
                         left=(4, "B4C6E7"), right=(4, "B4C6E7"))
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.alignment = (WD_ALIGN_PARAGRAPH.CENTER if i in align_center_cols
                           else WD_ALIGN_PARAGRAPH.LEFT)
            style_run(p.add_run(str(val)), size=font_size)

    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(6)
    sp.clear()
    return t


def callout(doc, title, text, *, fill=LIGHT, title_color=NAVY):
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = t.rows[0].cells[0]
    shade(c, fill)
    set_cell_margins(c, top=100, bottom=100, left=160, right=160)
    cell_borders(c, top=(4, NAVY_HEX), bottom=(4, NAVY_HEX),
                 left=(18, ACCENT_HEX), right=(4, NAVY_HEX))
    p = c.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    style_run(p.add_run(title + "  "), size=12, bold=True, color=title_color, font=HEAD_FONT)
    style_run(p.add_run(text), size=12)
    sp = doc.add_paragraph(); sp.paragraph_format.space_after = Pt(6); sp.clear()
    return t


def page_break(doc):
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def add_default_header(section, text):
    """Header for every page except the first (the body)."""
    hdr = section.header
    hdr.is_linked_to_previous = False
    p = hdr.paragraphs[0] if hdr.paragraphs else hdr.add_paragraph()
    p.clear()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para_border(p, bottom=(4, NAVY_HEX))
    r = p.add_run(text)
    style_run(r, size=10, color=GRAY, font=BODY_FONT, italic=True)


def add_default_footer(section, label_right="Trang "):
    """Footer for every page except the first — page number field."""
    footer = section.footer
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.clear()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para_border(p, top=(4, NAVY_HEX))
    p.paragraph_format.space_before = Pt(4)
    r1 = p.add_run(label_right)
    style_run(r1, size=10.5, color=GRAY, font=BODY_FONT)
    r2 = p.add_run()
    style_run(r2, size=10.5, color=GRAY, font=BODY_FONT)
    # PAGE field: begin(dirty) → instrText → separate → cached result → end,
    # so Word shows a number immediately and refreshes on update.
    r = r2._r
    fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), "begin"); fc.set(qn("w:dirty"), "true")
    it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = " PAGE "
    sep = OxmlElement("w:fldChar"); sep.set(qn("w:fldCharType"), "separate")
    res = OxmlElement("w:t"); res.text = "1"
    end = OxmlElement("w:fldChar"); end.set(qn("w:fldCharType"), "end")
    r.append(fc); r.append(it); r.append(sep); r.append(res); r.append(end)


def first_page_blank(doc, section):
    """Bind empty header/footer parts to the first page so the cover stays clean.

    python-docx 1.2.0 only ever writes the *default* header/footer references
    into sectPr — never the ``w:type="first"`` ones — even with ``titlePg`` on.
    We therefore create the two extra parts ourselves and register the
    ``first`` references, mirroring the OPC structure python-docx uses for the
    default parts (headerReference/footerReference with w:type + r:id).
    """
    from docx.oxml import parse_xml  # noqa: PLC0415
    from docx.parts.hdrftr import HeaderPart, FooterPart  # noqa: PLC0415

    hdr_xml = ('<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
               "<w:p/></w:hdr>")
    ftr_xml = hdr_xml.replace("<w:hdr ", "<w:ftr ").replace("</w:hdr>", "</w:ftr>")

    package = doc.part.package
    hdr_ct = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
    ftr_ct = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
    hpart = HeaderPart(package.next_partname("/word/header%d.xml"),
                       hdr_ct, parse_xml(hdr_xml), package)
    fpart = FooterPart(package.next_partname("/word/footer%d.xml"),
                       ftr_ct, parse_xml(ftr_xml), package)

    rid_h = doc.part.relate_to(hpart, RT.HEADER)
    rid_f = doc.part.relate_to(fpart, RT.FOOTER)

    sectPr = section._sectPr
    for tag, rid in (("headerReference", rid_h), ("footerReference", rid_f)):
        ref = OxmlElement("w:" + tag)
        ref.set(qn("w:type"), "first")
        ref.set(qn("r:id"), rid)
        titlePg = sectPr.find(qn("w:titlePg"))
        if titlePg is not None:
            titlePg.addprevious(ref)
        else:
            sectPr.append(ref)
    return hpart, fpart

    # 2. sectPr: insert the two first-page references (before titlePg for
    # schema order) and set titlePg.
    sectPr = section._sectPr
    for part, tag in ((hpart, "headerReference"), (fpart, "footerReference")):
        ref = sectPr.makeelement(qn("w:" + tag), {
            qn("w:type"): "first",
            qn("r:id"): doc.part.relate_to(part, RT.HEADER if tag == "headerReference" else RT.FOOTER),
        })
        # insert before the titlePg element (which comes after refs per schema)
        titlePg = sectPr.find(qn("w:titlePg"))
        if titlePg is not None:
            titlePg.addprevious(ref)
        else:
            sectPr.append(ref)
    return hpart, fpart


def add_toc(doc):
    p = doc.add_paragraph()
    run = p.add_run()
    fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), "begin"); fc.set(qn("w:dirty"), "true")
    it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve")
    it.text = r'TOC \o "1-2" \h \z \u'
    sep = OxmlElement("w:fldChar"); sep.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "Nhấn Ctrl+A rồi F9 để cập nhật mục lục."
    end = OxmlElement("w:fldChar"); end.set(qn("w:fldCharType"), "end")
    run._r.append(fc); run._r.append(it); run._r.append(sep)
    run._r.append(placeholder)
    run._r.append(end)


# ── Front matter: Tóm tắt, Lời cam đoan, Danh mục, Từ viết tắt ────────────

def build_tom_tat(doc):
    h1(doc, "TÓM TẮT")
    body(doc,
         "Báo cáo này trình bày việc thiết kế và vận hành một hệ thống phân tích cảm xúc mạng xã hội "
         "thời gian thực trên nền tảng Big Data. Hệ thống thu thập dữ liệu dư luận từ bảy nguồn "
         "khác nhau, phân tích cảm xúc bằng mô hình học sâu đa ngôn ngữ, kiểm tra an toàn và hiển thị "
         "trên bảng điều khiển trực quan theo dòng thời gian.")
    body(doc,
         "Kiến trúc chọn theo mô hình Lambda: lớp tốc độ (Kafka) tiếp nhận và đệm, lớp phân tích "
         "(Spark Streaming) gom cửa sổ theo thời gian, lớp phục vụ (FastAPI, Elasticsearch) phục vụ truy vấn. "
         "Toàn bộ hệ thống đóng gói bằng Docker Compose với 22 dịch vụ, bảo mật ở tầng Kafka bằng "
         "SASL/SCRAM-SHA-512 kèm ACL, và giám sát bằng Prometheus, Grafana, cAdvisor cùng Alertmanager.")
    body(doc,
         "Kết quả kiểm thử đo ngày 26/09/2026: 556 test, 548 đạt, 8 bỏ qua, độ phủ mã nguồn 84% "
         "trên thư mục src. Bộ test tích hợp chạy máy chủ bảng điều khiển thật cùng Elasticsearch giả "
         "qua socket thật và đã phát hiện ba lỗi sản xuất. Các thí nghiệm dữ liệu thật gồm phân tích "
         "2.000 bình luận YouTube (76% tiếng Việt), thu thập 1.218 bình luận Reddit qua trình duyệt "
         "50/50 thành công, và kiểm chứng tập dữ liệu 6.186 dòng cân bằng.")
    body(doc,
         "Những hạn chế còn lại được nêu thẳng trong Chương 6: chưa fine-tune mô hình trên tập dữ liệu "
         "của nhóm do thiếu GPU, chưa nâng kênh liên broker Kafka sang TLS, và thông lượng thực tế thấp hơn "
         "mục tiêu thiết kế do giới hạn tần suất của các nguồn dữ liệu thật.")
    body(doc, "Từ khóa: phân tích cảm xúc, dữ liệu lớn, xử lý ngôn ngữ tự nhiên, phân tích dư luận, "
              "Kiến trúc Lambda, Kafka, Spark, Elasticsearch, học sâu, PhoBERT.",
         first_indent=False)


def build_loi_cam_doan(doc):
    h1(doc, "LỜI CAM ĐOAN")
    body(doc,
         "Nhóm sinh viên cam đoan rằng báo cáo đồ án “Hệ thống phân tích cảm xúc mạng xã hội thời gian "
         "thực trên nền tảng Big Data” là kết quả của quá trình nghiên cứu và xây dựng của nhóm, "
         "dưới sự hướng dẫn của ThS. Nguyễn Hồ Duy Trí. Các số liệu, kết quả kiểm thử và thí nghiệm "
         "trong báo cáo đều được trích dẫn kèm nguồn từ mã nguồn và tài liệu của dự án.")
    body(doc,
         "Nhóm chịu trách nhiệm về toàn bộ nội dung báo cáo. Các ý kiến, hướng dẫn của giảng viên và "
         "những nguồn tài liệu tham khảo trích dẫn đều được ghi nhận và chỗ này chỉ là phần bổ sung "
         "cam đoan; toàn bộ phần trích dẫn được liệt kê ở mục Tài liệu tham khảo.")
    body(doc, "Thành viên nhóm ký tên:", first_indent=False)
    for name, sid in [("Nguyễn Lưu Nhật Minh", "23730190"),
                      ("Bùi Mạnh Sang", "23730221"),
                      ("Hồng Huy Vinh", "23730224"),
                      ("Huỳnh Thị Tuyết Nhân", "22730088")]:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p.paragraph_format.space_before = Pt(16)
        p.paragraph_format.space_after = Pt(0)
        style_run(p.add_run(f"{name} — {sid}"), size=13, font=BODY_FONT)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.space_after = Pt(0)
    style_run(p.add_run("(Ký và ghi rõ họ tên)"), size=11, italic=True, color=GRAY, font=BODY_FONT)
    page_break(doc)


def _index_table(doc, headers, rows, widths, note):
    table(doc, headers, rows, widths=widths)
    caption(doc, note)


def build_danh_muc_luoi_an(doc):
    h1(doc, "DANH MỤC HÌNH VÀ BẢNG")
    body(doc,
         "Các hình và bảng dưới đây được trích tự động từ văn bản báo cáo. Mục lục và danh mục này "
         "hiển thị đầy đủ sau khi cập nhật trường trong Word: chọn toàn bộ tài liệu (Ctrl+A) rồi nhấn F9.",
         first_indent=False)
    body(doc, "Danh mục hình", first_indent=False)
    _index_table(doc, ["Mã hình", "Tiêu đề"],
                [["Hình 2.1", "Kiến trúc Lambda của hệ thống"],
                 ["Hình 2.2", "Sơ đồ thành phần dịch vụ trong Docker Compose"],
                 ["Hình 3.1", "So sánh độ chính xác và độ trễ của các mô hình phân tích cảm xúc"],
                 ["Hình 4.1", "Thành phần hệ thống trên môi trường triển khai"],
                 ["Hình 5.1", "Kết quả kiểm thử đo ngày 26/09/2026"],
                 ["Hình 5.2", "Kết quả phân tích 2.000 bình luận YouTube"]],
                [3.0, 12.0], "Bảng — Danh mục hình được trích tự động từ nội dung báo cáo")
    body(doc, "Danh mục bảng", first_indent=False)
    _index_table(doc, ["Mã bảng", "Tiêu đề"],
                [["Bảng 1.1", "Đặc trưng vấn đề và mục tiêu thiết kế"],
                 ["Bảng 2.1", "Nguồn dữ liệu, tần suất và đặc tính thu thập"],
                 ["Bảng 2.2", "Thành phần lưu trữ và vai trò trong kiến trúc"],
                 ["Bảng 3.1", "Mô hình phân tích cảm xúc theo ngôn ngữ"],
                 ["Bảng 4.1", "Các lớp bảo mật đã triển khai và trạng thái kiểm chứng"],
                 ["Bảng 5.1", "Cơ cấu bộ kiểm thử đo ngày 26/09/2026"],
                 ["Bảng 5.2", "Kết quả thí nghiệm dữ liệu thật"],
                 ["Bảng 5.3", "Hiệu năng thiết kế và số đo thực tế"]],
                [3.0, 12.0], "Bảng — Danh mục bảng được trích tự động từ nội dung báo cáo")
    page_break(doc)


def build_tu_viet_tat(doc):
    h1(doc, "DANH MỤC TỪ VIẾT TẮT")
    table(doc, ["Từ viết tắt", "Ý nghĩa"],
          [["API", "Giao diện lập trình ứng dụng (Application Programming Interface)"],
           ["ACL", "Danh sách kiểm soát truy cập (Access Control List)"],
           ["CPU", "Đơn vị xử lý trung tâm (Central Processing Unit)"],
           ["DOCX", "Định dạng tài liệu Word của Microsoft (Office Open XML)"],
           ["ES", "Elasticsearch — hệ quản trị cơ sở dữ liệu tìm kiếm"],
           ["GPU", "Bộ xử lý đồ hoạ"],
           ["HDFS", "Hệ thống tệp phân tán Hadoop (Hadoop Distributed File System)"],
           ["JVM", "Máy ảo Java (Java Virtual Machine)"],
           ["LRU", "Chiến lược thay thế bộ nhớ đệm ít dùng nhất (Least Recently Used)"],
           ["NLP", "Xử lý ngôn ngữ tự nhiên (Natural Language Processing)"],
           ["ONNX", "Định dạng mô hình học máy mã nguồn mở"],
           ["OSS", "Phần mềm nguồn mở (Open Source Software)"],
           ["OWASP", "Dự án bảo mật ứng dụng web mở"],
           ["SCRAM", "Giao thức xác thực SASL (Salted Challenge Response Authentication Mechanism)"],
           ["SLA", "Cam kết chất lượng dịch vụ (Service Level Agreement)"],
           ["SSRF", "Yêu cầu từ phía máy chủ bị giả mạo (Server-Side Request Forgery)"],
           ["TLS", "Bảo mật tầng truyền tải (Transport Layer Security)"],
           ["TTL", "Thời gian sống (Time To Live)"],
           ["URL", "Địa chỉ tài nguyên thống nhất (Uniform Resource Locator)"],
           ["WS", "WebSocket"],
           ["XSS", "Chèn mã chéo trang (Cross-Site Scripting)"],
           ["ZooKeeper", "Dịch vụ đồng bộ phân tán cho hệ thống Kafka và Hadoop"]],
          widths=[3.4, 11.6])
    caption(doc, "Bảng — Danh mục từ viết tắt sử dụng trong báo cáo")
    page_break(doc)


# ── Charts (numbers from repo docs / benchmarks — no fabrication) ─────────

def chart_youtube():
    """YouTube real analysis — 2.000 comments SON TUNG 'COME MY WAY' (STATUS.md)."""
    fig, ax = plt.subplots(figsize=(7.2, 3.6), dpi=200)
    labels = ["POSITIVE", "NEUTRAL", "NEGATIVE"]
    vals = [45.8, 45.0, 9.3]
    colors = ["#38761D", "#A6A6A6", "#990000"]
    bars = ax.bar(labels, vals, color=colors, width=0.55, edgecolor="white", zorder=3)
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 1.0, f"{v}%",
                ha="center", va="bottom", fontsize=13, fontweight="bold", color="#1F3864")
    ax.set_ylim(0, 58)
    ax.set_ylabel("Tỷ lệ (%)", fontsize=11)
    ax.set_title("Phân bố cảm xúc — 2.000 bình luận YouTube (Sơn Tùng MTP)",
                 fontsize=12.5, fontweight="bold", color="#1F3864", pad=12)
    ax.grid(axis="y", linestyle="--", alpha=0.35, zorder=0)
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(labelsize=11)
    fig.text(0.5, -0.02, "76% bình luận tiếng Việt · nguồn: docs/STATUS.md",
             ha="center", fontsize=9, color="#595959")
    fig.tight_layout()
    path = os.path.join(ASSETS, "chart_youtube.png")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def chart_tests():
    """Test suite 2026-09-26: 548 passed / 8 skipped of 556; coverage 84%."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.6, 3.3), dpi=200)
    sizes = [548, 8]
    cols = ["#1F3864", "#C55010"]
    wedges, _ = ax1.pie(sizes, colors=cols, startangle=90,
                        wedgeprops=dict(width=0.42, edgecolor="white", linewidth=2))
    ax1.text(0, 0.12, "556", ha="center", va="center", fontsize=22,
             fontweight="bold", color="#1F3864")
    ax1.text(0, -0.22, "test cases", ha="center", va="center", fontsize=10, color="#595959")
    ax1.set_title("Kết quả test suite (26/09/2026)", fontsize=11.5,
                  fontweight="bold", color="#1F3864")
    ax1.legend(wedges, ["548 PASSED", "8 SKIPPED"], loc="lower center",
               bbox_to_anchor=(0.5, -0.24), ncol=2, frameon=False, fontsize=9.5)

    ax2.barh([0], [84], color="#1F3864", height=0.42, zorder=3)
    ax2.barh([0], [16], left=[84], color="#D9D9D9", height=0.42, zorder=3)
    ax2.text(42, 0, "84%", ha="center", va="center", color="white",
             fontsize=17, fontweight="bold", zorder=4)
    ax2.text(91.5, 0, "còn lại", ha="center", va="center", color="#595959", fontsize=9)
    ax2.set_xlim(0, 100); ax2.set_ylim(-0.5, 0.5)
    ax2.set_yticks([])
    ax2.set_xlabel("Coverage --cov=src (%)", fontsize=10)
    ax2.set_title("Độ phủ mã nguồn (src)", fontsize=11.5,
                  fontweight="bold", color="#1F3864")
    ax2.spines[["top", "right", "left"]].set_visible(False)
    ax2.tick_params(labelsize=9)

    fig.tight_layout()
    path = os.path.join(ASSETS, "chart_tests.png")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def chart_services():
    """Service composition: base stack (20) vs boot prod stack (22)."""
    fig, ax = plt.subplots(figsize=(7.4, 3.8), dpi=200)
    cats = ["Miền hạ tầng\n(Kafka, ZK, HDFS, ES,\nSpark, Schema Registry)",
            "Ứng dụng\n(NLP, dashboard,\nanalyzer, alerting,\nRSS/HN producers)",
            "Giám sát\n(Prometheus, Grafana,\nAlertmanager, exporters)"]
    base = [9, 6, 5]     # ~20 services in docker-compose.yml (dev)
    boot = [9, 7, 6]     # 22 running in boot prod stack
    x = range(len(cats))
    w = 0.36
    b1 = ax.bar([i - w / 2 for i in x], base, w, label="Compose dev (≈20 services)",
                color="#1F3864", zorder=3)
    b2 = ax.bar([i + w / 2 for i in x], boot, w, label="Boot stack prod (22 services)",
                color="#C55010", zorder=3)
    for bars in (b1, b2):
        for b in bars:
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.15,
                    str(int(b.get_height())), ha="center", fontsize=10,
                    fontweight="bold", color="#1F3864")
    ax.set_xticks(list(x)); ax.set_xticklabels(cats, fontsize=9.5)
    ax.set_ylabel("Số service", fontsize=10.5)
    ax.set_title("Thành phần hệ thống trên 1 VM (docker-compose)",
                 fontsize=12.5, fontweight="bold", color="#1F3864", pad=10)
    ax.legend(frameon=False, fontsize=9.5, loc="upper right")
    ax.grid(axis="y", linestyle="--", alpha=0.35, zorder=0)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_ylim(0, 11)
    fig.tight_layout()
    path = os.path.join(ASSETS, "chart_services.png")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def chart_pipeline():
    """Lambda architecture diagram — matplotlib patches.

    5 bands (top→bottom): Ingestion · Broker · Processing (Speed|Batch) ·
    Storage (HDFS|ES) · Serving. Solid arrows = write path; dashed = read path.
    """
    fig, ax = plt.subplots(figsize=(8.6, 6.0), dpi=200)
    ax.set_xlim(0, 100); ax.set_ylim(-8, 66)
    ax.axis("off")

    def box(x, y, w, h, text, fc, fs=9.5, bold=True):
        ax.add_patch(FancyBboxPatch((x, y), w, h,
                     boxstyle="round,pad=0.25,rounding_size=1.4",
                     facecolor=fc, edgecolor="white", linewidth=1.4, zorder=3))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontsize=fs, color="white", fontweight="bold" if bold else "normal",
                zorder=4, linespacing=1.3)

    def arrow(x1, y1, x2, y2, color="#1F3864", dashed=False):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2),
                     arrowstyle="-|>", mutation_scale=13,
                     color=color, linewidth=1.6, zorder=2,
                     linestyle="--" if dashed else "-"))

    # Layer bands
    bands = [
        (55, 66, "TẦNG THU THẬP (INGESTION)", "#EAF0FA"),
        (41, 52, "MESSAGE BROKER", "#E2ECF8"),
        (25, 38, "TẦNG XỬ LÝ — SPEED & BATCH LAYER", "#EAF0FA"),
        (10, 22, "TẦNG LƯU TRỮ (STORAGE)", "#E2ECF8"),
        (-5, 7, "TẦNG PHỤC VỤ — SERVING LAYER", "#EAF0FA"),
    ]
    for y0, y1, label, tint in bands:
        ax.add_patch(FancyBboxPatch((1, y0), 98, y1 - y0,
                     boxstyle="round,pad=0.2,rounding_size=1",
                     facecolor=tint, edgecolor="#B4C6E7", linewidth=1, zorder=1))
        ax.text(3.2, y1 - 1.6, label, fontsize=8.5, color="#1F3864",
                fontweight="bold", va="center", ha="left", zorder=5)

    # Producers row (ingestion)
    sources = ["Simulated\n(Sentiment140)", "Reddit\n(PRAW)", "HackerNews",
               "NewsAPI", "YouTube\nData API", "RSS\n(24 feeds)", "Data Bot",
               "Crawler\n(Bing/Google News)"]
    x0, bw, gap = 3.5, 10.6, 1.4
    producer_tails = []
    for i, s in enumerate(sources):
        cx = x0 + i * (bw + gap) + bw / 2
        producer_tails.append(cx)
        box(cx - bw / 2, 56.5, bw, 7.0, s, "#2E5496", fs=7.6)

    # Kafka (broker)
    box(30, 42.5, 40, 6.5,
        "KAFKA  ·  social-media-topic  ·  3 partitions  ·  168h\n"
        "SASL/SCRAM-SHA-512  ·  AclAuthorizer  ·  DLQ", "#C55010", fs=8.6)

    # Speed + Batch (processing)
    box(14, 26.5, 34, 7.5,
        "Spark Structured Streaming 3.3\nmicro-batch 5s · mapPartitions\n"
        "NLP batch HTTP · failOnDataLoss", "#1F3864", fs=8.4)
    box(56, 26.5, 30, 7.5,
        "Batch Layer (ngày)\nbatch_analysis · ml_train\nTF-IDF + LR / SVC / NB",
        "#4A6FA5", fs=8.4)

    # Storage
    box(14, 11.5, 24, 7.5, "HDFS 3.2.1 — Parquet\ncold storage\ncheckpoint + replay",
        "#2E5496", fs=8.6)
    box(44, 11.5, 24, 7.5, "Elasticsearch 8.12\nhot storage\nupsert theo comment_id",
        "#2E5496", fs=8.6)

    # Serving
    box(3, -4, 21, 8, "React Dashboard\n:8008 · WebSocket 2s\nKPI · Feed · Alert",
        "#1F3864", fs=8.0)
    box(27, -4, 21, 8, "Alerting Service\nwebhook · Z-score\nPrometheus :9101",
        "#4A6FA5", fs=8.0)
    box(51, -4, 21, 8, "Analyzer API\n:8010 · /api/analyze\nforward_auth token",
        "#4A6FA5", fs=8.0)
    box(75, -4, 21, 8, "Caddy :8090 + Grafana\nPrometheus · exporters\n→ sentiment.caphesuachua.blog",
        "#2E5496", fs=7.6)

    # Arrows — producers funnel into Kafka
    for cx in producer_tails:
        arrow(cx, 56.2, 50, 49.4)
    arrow(50, 42.2, 31, 34.4)          # kafka → spark
    arrow(26, 26.2, 26, 19.4)          # spark → hdfs
    arrow(38, 26.2, 52, 19.4)          # spark → es
    arrow(68, 26.2, 56, 19.4)          # batch → es
    arrow(30, 11.2, 30, 26.2, dashed=True)   # hdfs → batch (đọc Parquet, dashed = read)
    arrow(47, 11.2, 18, -3.6, dashed=True)   # es → dashboard
    arrow(51, 11.2, 38, -3.6, dashed=True)   # es → alerting
    arrow(56, 11.2, 62, -3.6, dashed=True)   # es → analyzer
    arrow(63, 11.2, 82, -3.6, dashed=True)   # es → grafana

    ax.text(50, -7.8,
            "Kiến trúc Lambda — producers + crawler → Kafka → Speed/Batch → HDFS/ES → Serving "
            "(đường đứt: luồng đọc)",
            ha="center", fontsize=8.5, style="italic", color="#595959")
    fig.tight_layout()
    path = os.path.join(ASSETS, "chart_pipeline.png")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def chart_nlp():
    """Language routing decision diagram."""
    fig, ax = plt.subplots(figsize=(7.6, 3.2), dpi=200)
    ax.set_xlim(0, 100); ax.set_ylim(-6, 34); ax.axis("off")

    def box(x, y, w, h, text, fc, fs=9.5):
        ax.add_patch(FancyBboxPatch((x, y), w, h,
                     boxstyle="round,pad=0.25,rounding_size=1.2",
                     facecolor=fc, edgecolor="white", linewidth=1.4, zorder=3))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontsize=fs, color="white", fontweight="bold", zorder=4, linespacing=1.3)

    def arrow(x1, y1, x2, y2):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                     mutation_scale=13, color="#1F3864", linewidth=1.6, zorder=2))

    box(2, 11, 20, 10, "Văn bản\n(comment / bài viết)", "#2E5496", 10)
    box(28, 11, 24, 10, "Heuristic dấu tiếng Việt\n(+ fastText, tùy chọn)", "#C55010", 9.5)
    box(62, 21, 34, 9, "Tiếng Việt → PhoBERT (wonrax)", "#1F3864", 9.5)
    box(62, 10, 34, 9, "Tiếng Anh → XLM-R ONNX / VADER", "#4A6FA5", 9.5)
    box(62, -1, 34, 8.5, "Khác (CJK, Cyrillic…) → NEUTRAL", "#7F9DB9", 9)

    arrow(22.4, 16, 27.6, 16)
    arrow(52.4, 18, 61.6, 25)
    arrow(52.4, 16, 61.6, 14.5)
    arrow(52.4, 13, 61.6, 4)

    ax.text(50, -5.2,
            "Fallback: VN → underthesea/vn_lexicon (không bao giờ VN→VADER im lặng) · EN → VADER",
            ha="center", fontsize=8.5, style="italic", color="#595959")
    fig.tight_layout()
    path = os.path.join(ASSETS, "chart_nlp.png")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


# ── Cover ──────────────────────────────────────────────────────────────────

def build_cover(doc):
    t = doc.add_table(rows=1, cols=1)
    c = t.rows[0].cells[0]
    shade(c, NAVY_HEX)
    set_cell_margins(c, top=140, bottom=140, left=200, right=200)
    p = c.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(p.add_run("TRƯỜNG:  ……………………………………    ·    KHOA:  ……………………………………"),
              size=12, color=WHITE, font=BODY_FONT)

    sp = doc.add_paragraph(); sp.paragraph_format.space_after = Pt(26); sp.clear()

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(6)
    style_run(p.add_run("ĐỒ ÁN TỐT NGHIỆP"), size=26, bold=True, color=NAVY, font=HEAD_FONT, spacing=2)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(4)
    style_run(p.add_run("HỆ THỐNG PHÂN TÍCH CẢM XÚC MẠNG XÃ HỘI THỜI GIAN THỰC"),
              size=17, bold=True, color=NAVY, font=HEAD_FONT)
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(4)
    style_run(p.add_run("TRÊN NỀN TẢNG BIG DATA"), size=17, bold=True, color=NAVY, font=HEAD_FONT)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(16)
    style_run(p.add_run("Real-time Social Media Sentiment Analysis on a Big Data Platform"),
              size=13, italic=True, color=GRAY, font=BODY_FONT)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(18)
    r = p.add_run("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    style_run(r, size=12, color=ACCENT)

    callout(doc, "Kiến trúc:",
            "Kafka (SCRAM-SHA-512) · Spark Structured Streaming (5s) · "
            "NLP PhoBERT/XLM-R/VADER · Elasticsearch + HDFS · React Dashboard · "
            "Prometheus/Grafana — toàn bộ chạy trên 1 VM với docker-compose.")

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(8)
    style_run(p.add_run("NHÓM NGHIÊN CỨU"), size=14, bold=True, color=NAVY, font=HEAD_FONT, spacing=1.5)

    members = [
        ("1", "Nguyễn Lưu Nhật Minh", "23730190"),
        ("2", "Bùi Mạnh Sang", "23730221"),
        ("3", "Hồng Huy Vinh", "23730224"),
        ("4", "Huỳnh Thị Tuyết Nhân", "22730088"),
    ]
    table(doc, ["STT", "Họ và tên", "Mã số sinh viên"], members,
          widths=[2.0, 8.5, 5.5], align_center_cols={0, 2}, font_size=12.5)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    style_run(p.add_run("GIẢNG VIÊN HƯỚNG DẪN"), size=13, bold=True, color=NAVY, font=HEAD_FONT, spacing=1.5)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(22)
    style_run(p.add_run("ThS. Nguyễn Hồ Duy Trí"), size=15, bold=True, color=ACCENT, font=HEAD_FONT)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(p.add_run("Tháng 9 năm 2026"), size=13, color=GRAY, font=BODY_FONT)

    page_break(doc)


# ── Body ───────────────────────────────────────────────────────────────────

def build_loi_nhan(doc):
    h1(doc, "LỜI CẢM ƠN")
    body(doc,
         "Trước tiên, nhóm nghiên cứu xin gửi lời cảm ơn chân thành nhất đến ThS. Nguyễn Hồ Duy Trí — "
         "Giảng viên hướng dẫn — người đã tận tình chỉ bảo, góp ý và định hướng để đồ án đi đúng hướng "
         "từ giai đoạn nghiên cứu kiến trúc Lambda đến khi hệ thống chạy được trên môi trường thật.")
    body(doc,
         "Nhóm cũng xin cảm ơn quý thầy cô khoa đã truyền đạt kiến thức về Big Data, xử lý ngôn ngữ tự nhiên "
         "và kỹ thuật phần mềm; cảm ơn các thành viên trong nhóm đã phối hợp suốt các mốc G1–G4; "
         "cảm ơn cộng đồng mã nguồn mở Apache Kafka, Apache Spark, Elastic, Hugging Face và các nhà cung cấp API "
         "mà dự án đã xây dựng dựa trên đó.")
    body(doc,
         "Báo cáo này được viết dựa trên trạng thái thực tế của mã nguồn, tài liệu và số liệu đo được "
         "(kiểm thử, benchmark, thí nghiệm) trong kho dự án. Những phần chưa đạt, nhóm xin ghi rõ ở "
         "mục giới hạn và hướng phát triển thay vì phóng đại.")
    page_break(doc)

    h1(doc, "MỤC LỤC")
    add_toc(doc)
    page_break(doc)


def build_ch1(doc):
    h1(doc, "CHƯƠNG 1 — GIỚI THIỆU DỰ ÁN")

    h2(doc, "1.1 Đặt vấn đề")
    body(doc,
         "Mạng xã hội và báo chí điện tử sinh ra lượng dữ liệu dư luận khổng lồ mỗi ngày. Để nắm được "
         "công chúng nghĩ gì về một sản phẩm, sự kiện hay thương hiệu, cần xử lý đồng thời ba thử thách: "
         "quy mô (Volume), tốc độ (Velocity) và ngôn ngữ đa dạng (Variety). Dữ liệu cảm xúc lại càng phức "
         "tạp hơn vì tiếng Việt có dấu, teencode, emoji và câu nghĩa bóng mà các mô hình tiếng Anh mặc định xử "
         "lý kém.")
    body(doc,
         "Đồ án xây dựng một hệ thống phân tích cảm xúc thời gian thực chạy hoàn toàn trên nền tảng Big Data "
         "mã nguồn mở: thu thập đa nguồn → hàng đợi tin nhắn → xử lý streaming → lưu trữ hai tầng (nóng/lạnh) "
         "→ trực quan hóa và cảnh báo. Toàn bộ hệ thống được thiết kế để vận hành trên MỘT máy ảo bằng "
         "docker-compose — “phân tán theo thành phần, không phân tán theo node” — phù hợp ngân sách sinh viên "
         "và vẫn giữ được tính chất của kiến trúc Lambda.")

    h2(doc, "1.2 Mục tiêu")
    numbered(doc, "Xây dựng pipeline Lambda hoàn chỉnh: 7 producer + crawler → Kafka → Spark Structured Streaming (micro-batch 5s) → Elasticsearch/HDFS.")
    numbered(doc, "Hỗ trợ cảm xúc đa ngôn ngữ: tiếng Việt (PhoBERT), tiếng Anh (XLM-R ONNX/VADER), ngôn ngữ khác gán NEUTRAL trung thực.")
    numbered(doc, "Trực quan hóa thời gian thực bằng dashboard React đẩy qua WebSocket 2 giây, kèm phát hiện bất thường Z-score.")
    numbered(doc, "Đảm bảo an toàn dữ liệu và hệ thống: xác thực Kafka SASL/SCRAM, xác thực Elasticsearch mặc định bật, hợp đồng failOnDataLoss, chống SSRF, xác thực WebSocket.")
    numbered(doc, "Chứng minh bằng kiểm thử và thí nghiệm thật: 556 test case, coverage 84%, benchmark crawl Reddit 50/50, phân tích 2.000 bình luận YouTube.")

    h2(doc, "1.3 Đặc điểm dữ liệu — khung 4V")
    table(doc,
          ["Thuật ngữ", "Biểu hiện trong dự án"],
          [
              ["Volume", "Sentiment140 1,6 triệu tweet làm nguồn mô phỏng; 20.822 bình luận tiếng Việt đã thu thập (13.036 Facebook + 7.786 e-commerce); mục tiêu thiết kế ~10.000 msg/s."],
              ["Velocity", "Micro-batch 5 giây của Spark; đẩy dashboard 2 giây/lần qua WebSocket; 7 producer chạy song song (poll 30–180 s tùy nguồn)."],
              ["Variety", "7 nguồn dữ liệu + crawler: Reddit, HackerNews, NewsAPI, YouTube, RSS (24 feed), Sentiment140, Data Bot; văn bản VN/EN, teencode, emoji, URL."],
              ["Veracity", "Dead Letter Queue cho bản ghi hỏng; upsert idempotent theo comment_id; hợp đồng security/data-truth (SECURITY-CONTRACT) + báo cáo xác minh 103-agent."],
          ],
          widths=[3.0, 13.0], align_center_cols={0})

    h2(doc, "1.4 Câu hỏi nghiên cứu")
    bullet(doc, "Có thể xây dựng pipeline cảm xúc thời gian thực đạt độ trễ nhỏ hơn 10 giây (nguồn → dashboard) trên 1 VM ngân sách thấp không?")
    bullet(doc, "Làm sao giữ trung thực ngôn ngữ khi mô hình không chắc chắn — không gán nhãn cảm xúc bừa bãi?")
    bullet(doc, "Làm sao chứng minh hệ thống “chạy thật” thay vì chỉ chạy demo giả — bằng kiểm thử, benchmark và xác minh độc lập?")


def build_ch2(doc):
    h1(doc, "CHƯƠNG 2 — KIẾN TRÚC HỆ THỐNG")

    h2(doc, "2.1 Tổng quan kiến trúc Lambda")
    body(doc,
         "Hệ thống áp dụng kiến trúc Lambda kinh điển với bốn tầng: thu thập (ingestion), xử lý tốc độ "
         "(speed layer — Spark streaming 5s), xử lý lô (batch layer — tích lũy ngày + huấn luyện ML) và "
         "phục vụ (serving — Elasticsearch nóng, HDFS lạnh, dashboard, alerting, analyzer, giám sát).")
    add_image(doc, chart_pipeline(), width_cm=16.0)
    caption(doc, "Hình 2.1 — Sơ đồ kiến trúc Lambda của hệ thống (nguồn: docs/ARCHITECTURE.md, docker-compose.boot.yml)")

    h2(doc, "2.2 Tầng thu thập — producer và crawler")
    body(doc,
         "Toàn bộ producer kế thừa chung module base_producer.py (factory Kafka acks=all, nén gzip, "
         "retry, StatsTracker, shutdown grace) và đều ghi vào MỘT topic social-media-topic để xử lý hợp nhất.")
    table(doc,
          ["Producer", "Nguồn", "Xác thực", "Tần suất"],
          [
              ["simulated", "Sentiment140 CSV (1,6 triệu tweet)", "Không", "2 msg/s (mặc định)"],
              ["reddit", "Reddit PRAW", "OAuth2", "stream thời gian thực"],
              ["hackernews", "Firebase HN API", "Không", "poll 60s"],
              ["newsapi", "NewsAPI.org", "API key", "poll 60s"],
              ["youtube", "YouTube Data API v3", "API key", "poll 30s"],
              ["rss", "24 feed RSS/Atom (VN + thế giới)", "Không", "poll 180s"],
              ["data_bot", "Đa nguồn (RSS + HN + NewsAPI)", "Hỗn hợp", "liên tục"],
              ["crawler", "Bing News / Google News + scrape URL", "Không", "theo yêu cầu từ dashboard"],
          ],
          widths=[3.2, 6.6, 2.6, 3.6], align_center_cols={0, 2})
    body(doc,
         "Crawler (thanh crawl trên dashboard) có ba chế độ: crawl theo từ khóa (tìm Bing News trước, "
         "Google News dự phòng), scrape một URL và kích hoạt lại nguồn RSS. Kết quả được đẩy vào Kafka "
         "với comment_id dạng crawl_<md5> và url được giữ nguyên để trỏ ngược nguồn gốc.")

    h2(doc, "2.3 Message broker — Kafka")
    table(doc,
          ["Thông số", "Giá trị"],
          [
              ["Phiên bản", "Confluent Platform 7.3.0 (cp-kafka, cp-zookeeper)"],
              ["Topic chính", "social-media-topic — 3 partitions, replication 1, retention 168 giờ"],
              ["Topic dự phòng", "dead-letter-queue (DLQ) cho bản ghi hỏng"],
              ["Xác thực", "SASL_PLAINTEXT + SCRAM-SHA-512 (user admin/client), không còn listener không xác thực"],
              ["Phân quyền", "kafka.security.authorizer.AclAuthorizer, super.users=User:admin, mặc định deny"],
              ["Bảo mật nội bộ", "Inter-broker SASL_PLAINTEXT_INTERNAL (SCRAM-SHA-512); nâng SASL_SSL + ssl.client.auth=required là mục P2 trong hợp đồng SECURITY-CONTRACT"],
              ["Định dạng", "JSON mặc định; Avro tùy chọn qua Schema Registry"],
          ],
          widths=[4.0, 12.0])
    body(doc,
         "Hai giai đoạn bootstrap (scripts/bootstrap_kafka_security.sh): giai đoạn 1 ghi JAAS trước khi "
         "broker khởi động (broker từ chối boot nếu thiếu), giai đoạn 2 tạo user SCRAM qua ZooKeeper. "
         "Đoạn đường dữ liệu SCRAM đã được kiểm chứng end-to-end ngày 29/08/2026: login cả hai listener, "
         "produce → offset chạy 0→5, consume đọc lại được.")

    h2(doc, "2.4 Tầng xử lý tốc độ — Spark Structured Streaming")
    body(doc,
         "spark_processor.py chạy micro-batch 5 giây: đọc JSON từ Kafka → kiểm tra hợp lệ (bản ghi hỏng "
         "đẩy sang DLQ) → làm sạch văn bản (dùng chung nlp/preprocess.py — DRY với service NLP) → token "
         "+ bỏ stopwords → chấm điểm cảm xúc theo lô qua mapPartitions gọi HTTP /batch_predict tới "
         "NLP service (batch 100, cache LRU 4096, circuit breaker sau 3 lỗi) → ghi song song:")
    bullet(doc, "HDFS Parquet (lạnh) — append, path /user/hadoop/reddit_data, checkpoint trên HDFS để replay.", bold_prefix="Cold: ")
    bullet(doc, "Elasticsearch (nóng) — bulk tối đa 1.000 bản ghi / 5 MB, upsert theo comment_id (idempotent).", bold_prefix="Hot: ")
    body(doc,
         "Hợp đồng dữ liệu: at-least-once kết hợp sink idempotent (KHÔNG tuyên bố exactly-once); "
         "failOnDataLoss=true mặc định; trước mỗi lần start có script validate_kafka_offsets.py đối chiếu "
         "checkpoint offset với đầu topic — biện pháp giảm thiểu lỗi SPARK-49878 (offset sai âm thầm).")
    callout(doc, "Lưu ý vận hành:",
            "spark-submit container import mã nguồn từ app_deps.zip — thay đổi src/ cần rebuild zip và "
            "tạo lại container (ghi trong RUNBOOK).")

    h2(doc, "2.5 Tầng xử lý lô — Batch & ML")
    body(doc,
         "batch_analysis.py đọc Parquet tích lũy, tính tổng hợp theo ngày (điểm trung bình, tỷ lệ "
         "POS/NEG/NEU) và ghi ngược vào index sentiment_insights_daily trên Elasticsearch cho bảng điều "
         "khiển lịch sử. ml_train_pipeline.py thực hiện ma trận so sánh đặc trưng (HashingTF vs "
         "CountVectorizer + IDF, n-gram 1–3, ChiSqSelector tùy chọn) và mô hình (Logistic Regression, "
         "LinearSVC, NaiveBayes), chọn theo độ chính xác validation và lưu model về HDFS.")

    h2(doc, "2.6 Tầng lưu trữ hai cấp")
    table(doc,
          ["Tầng", "Công nghệ", "Vai trò", "Đặc tính"],
          [
              ["Nóng", "Elasticsearch 8.12", "Phục vụ bảng điều khiển, tìm kiếm, tổng hợp", "upsert idempotent theo comment_id; xác thực es_app mặc định bật"],
              ["Lạnh", "HDFS 3.2.1 (Parquet)", "Tái xử lý, huấn luyện ML, checkpoint Spark", "append-only; replay được từ Kafka retention 168h"],
          ],
          widths=[2.0, 4.2, 5.2, 4.6], align_center_cols={0})

    h2(doc, "2.7 Tầng phục vụ")
    bullet(doc, "React (TypeScript + Vite + Recharts) trên cổng 8008, nhận đẩy WebSocket mỗi 2s, REST gồm /api/stats, /api/comments, /api/search, /api/scores, /api/trend, /api/health; entry bundle giảm 586 kB → 35,4 kB nhờ manualChunks đưa recharts sang chunk riêng (charts chunk 539,7 kB, chỉ tải khi mở biểu đồ).", bold_prefix="Dashboard: ")
    bullet(doc, "Khi chạy bằng docker-compose (giá trị thực tế): daemon poll ES mỗi 60s, cửa sổ 900s, cảnh báo khi tỷ lệ negative > 30% → webhook Slack/Discord/Telegram + metric Prometheus :9101; phát hiện bất thường Z-score |z| > 2,5 trên cửa sổ 30 mẫu. Ba tham số này lấy từ biến môi trường và alerting-service không khai báo env_file, nên docker-compose.yml đặt cứng 900 s / 60 s / 30% và ghi đè hoàn toàn giá trị mặc định trong mã (120 s / 30 s / 25%) cũng như giá trị trong .env.", bold_prefix="Alerting: ")
    bullet(doc, "FastAPI :8010 (qua Caddy forward_auth, token X-Analyzer-Token fail-closed): phân tích on-demand YouTube/Reddit/text, ghi thẳng vào ES với _id idempotent; rate limit 10 req/60s/IP.", bold_prefix="Analyzer: ")
    bullet(doc, "Caddy :8090 làm entry duy nhất (local + Cloudflare Tunnel → https://sentiment.caphesuachua.blog), route /api/analyze → analyzer, còn lại → dashboard; Prometheus + Grafana + Alertmanager giám sát hạ tầng.", bold_prefix="Caddy + Monitoring: ")


def build_ch3(doc):
    h1(doc, "CHƯƠNG 3 — XỬ LÝ NGÔN NGỮ & HỌC MÁY")

    h2(doc, "3.1 Pipeline tiền xử lý văn bản")
    numbered(doc, "Làm sạch & chuẩn hóa Unicode: bỏ URL/mention, chuẩn emoji thành từ cảm xúc, GIỮ dấu tiếng Việt (bộ làm sạch dùng chung preprocess.py giữa Spark và FastAPI).")
    numbered(doc, "Phát hiện ngôn ngữ: heuristic dấu tiếng Việt + danh từ dừng tiếng Việt không dấu và regex script không-La-tinh; nếu cài fastText lid.176 thì dùng mô hình đó khi có sẵn.")
    numbered(doc, "Token hóa (Spark Tokenizer) và bỏ stopwords (StopWordsRemover 181 từ (danh sách mặc định tiếng Anh của Spark)).")
    numbered(doc, "Chấm điểm cảm xúc theo lộ trình ngôn ngữ (xem Hình 3.1).")

    add_image(doc, chart_nlp(), width_cm=15.5)
    caption(doc, "Hình 3.1 — Lộ trình định tuyến ngôn ngữ và mô hình cảm xúc (nlp/language_router.py)")

    h2(doc, "3.2 Mô hình cảm xúc")
    table(doc,
          ["Nhóm", "Mô hình", "Trạng thái", "Vai trò"],
          [
              ["Tiếng Việt", "wonrax/phobert-base-vietnamese-sentiment", "ĐANG DÙNG", "Chấm điểm primary cho VN; kiểm chứng 6/6 comment Sơn Tùng MTP kể cả teencode không dấu"],
              ["Tiếng Anh", "XLM-R ONNX int8 + VADER", "Chỉ dùng khi tệp model ONNX nạp được; VADER dự phòng", "Nếu model không nạp được → VADER (không bao giờ im lặng)"],
              ["Không-La-tinh", "—", "Đúng luật", "Gán NEUTRAL trung thực, không đoán bừa (CJK/Cyrillic/Ả Rập…)"],
              ["Batch ML", "TF-IDF + LR / LinearSVC / NB (Spark ML)", "Huấn luyện được trên Parquet", "Lớp batch layer; so sánh theo validation accuracy"],
              ["Lexicon", "VADER + vn_lexicon, underthesea", "Dự phòng", "Fallback khi service/model lỗi; circuit breaker 3 lỗi → mở 30s"],
          ],
          widths=[2.6, 4.6, 3.4, 5.4], align_center_cols={0})
    callout(doc, "Trung thực số liệu:",
            "Dự án CHƯA đo accuracy/F1 của cặp TF-IDF so với PhoBERT trên cùng một tập đánh giá — "
            "bảng thuật toán ở đây chỉ ghi trạng thái thật (đang dùng / dự phòng / thiết kế), "
            "không bịa chỉ số.",
            fill="FCE4D6", title_color=ACCENT)

    h2(doc, "3.3 Tối ưu hiệu năng NLP")
    bullet(doc, "Phiên bản ONNX được ghim intra_op_num_threads theo CPU quota cgroup — thực nghiệm từ 25,8 s/lượt (16 thread tranh chấp) xuống ~0,6 s/lượt (1 thread) trên quota 0,5 CPU.")
    bullet(doc, "Batch 100/request + cache LRU 4096 + circuit breaker trong nlp_client.py; model nạp ấm (warm-up) lúc khởi động FastAPI.")
    bullet(doc, "Score convention: POS +0,6×prob, NEG −0,6×prob, NEU 0 — điểm trong [−1; 1] để dashboard so sánh được.")

    h2(doc, "3.4 Bộ dữ liệu tiếng Việt")
    body(doc,
         "Nhóm đã thu thập 20.822 mẫu thô (13.036 bình luận Facebook + 7.786 bình luận e-commerce), "
         "sau làm sạch và cân bằng còn 6.186 dòng (2.062 mỗi lớp POS/NEG/NEU) trong data/vn/ — dùng "
         "cho đánh giá và là nguồn cho lần fine-tune tương lai (script đã sẵn sàng trong nlp/finetune/).")


def build_ch4(doc):
    h1(doc, "CHƯƠNG 4 — TRIỂN KHAI, BẢO MẬT & GIÁM SÁT")

    h2(doc, "4.1 Triển khai docker-compose trên 1 VM")
    add_image(doc, chart_services(), width_cm=15.0)
    caption(doc, "Hình 4.1 — Thành phần hệ thống: compose dev (≈20 service) và boot stack production (22 service)")
    body(doc,
         "Mô hình triển khai duy nhất: docker-compose + tên miền (các tầng Kubernetes/Helm/cloud đã ngừng "
         "dựng ngày 19/09/2026 theo định hướng dự án). File docker-compose.boot.yml là stack production "
         "thực chạy (project bigdata-boot); một số cổng host được remap để không đụng stack dev:")
    table(doc,
          ["Service", "Cổng dev", "Cổng boot (prod)", "Ghi chú"],
          [
              ["Dashboard (HTTP + WS)", "8008", "8008 (+8009 TLS)", "Truy cập qua Caddy :8090"],
              ["Elasticsearch", "9200", "9201", "Trong mạng container vẫn :9200"],
              ["NLP FastAPI", "8000", "8002", "/docs Swagger"],
              ["Schema Registry", "8082", "8084", "—"],
              ["Spark Worker UI", "8081", "8082", "Spark Master giữ 8080"],
              ["Grafana", "3000", "3030", "Credential ép buộc ở prod"],
          ],
          widths=[4.6, 3.0, 4.2, 4.2], align_center_cols={1, 2})
    body(doc,
         "Cổng ra công khai duy nhất: Cloudflare Tunnel lxd-cluster → https://sentiment.caphesuachua.blog "
         "→ 127.0.0.1:8090 (Caddy). Không mở port nào trên router; SPA/WS và auth cùng origin nên "
         "không cần CORS.")

    h2(doc, "4.2 Bảo mật — 6 lớp phòng thủ")
    table(doc,
          ["Lớp", "Biện pháp", "Trạng thái"],
          [
              ["Kafka", "SASL/SCRAM-SHA-512 + AclAuthorizer; inter-broker SASL_PLAINTEXT_INTERNAL (TLS là P2)", "Đã kiểm chứng live 29/08/2026"],
              ["Elasticsearch", "xpack.security mặc định ON; app user es_app tách khỏi superuser", "Mặc định bật (ES_AUTH=true)"],
              ["Spark", "failOnDataLoss=true + validate_kafka_offsets.py trước start", "Hợp đồng bắt buộc"],
              ["Dashboard", "Bearer token fail-closed; WS auth qua subprotocol dashboard-auth.<rng>; xoay token bootstrap", "46/46 regression security"],
              ["Analyzer/Crawler", "X-Analyzer-Token forward_auth; SSRF allowlist mặc định deny + chống DNS-rebinding fail-closed", "P0/P1 đã fix"],
              ["CI & secret", "gitleaks trong GitHub Actions; docker daemon cap_drop ALL, bind loopback", "Đang bật"],
          ],
          widths=[3.0, 8.6, 4.4])
    body(doc,
         "Bộ test test_security.py gồm 46 test phủ: SSRF allowlist, WS upgrade auth (kể cả hồi quy "
         "viết hoa header), path traversal, rate limit (3 lệnh crawl/10s/kết nối + 1 slot crawl/60s), "
         "giới hạn input: dịch vụ NLP giới hạn 4096 ký tự cho mỗi văn bản và 1000 mục cho /batch_predict; lệnh /api/comments của bảng điều khiển giới hạn limit 1..500; analyzer cắt văn bản ở 4000 ký tự và max_comments ở 1000.")

    h2(doc, "4.3 Giám sát & cảnh báo")
    bullet(doc, "Prometheus scrape ES exporter, cAdvisor, NLP /metrics, alerting :9101, Alertmanager; rule cảnh báo: HighNegativeSentiment, LowThroughput, ESHeapUsageHigh, KafkaOffline, model-unavailable, high-fallback-rate.")
    bullet(doc, "Grafana dashboard dựng sẵn cho hạ tầng; route 2 tầng Alertmanager (critical lặp 1h, mặc định 4h).")
    bullet(doc, "Alerting daemon phát webhook khi tỷ lệ negative vượt ngưỡng; log nổi bật + metric Prometheus.")


def build_ch5(doc):
    h1(doc, "CHƯƠNG 5 — KIỂM THỬ, THÍ NGHIỆM & KẾT QUẢ")

    h2(doc, "5.1 Chất lượng phần mềm")
    add_image(doc, chart_tests(), width_cm=15.5)
    caption(doc, "Bảng 5.1 — Cơ cấu bộ kiểm thử đo ngày 26/09/2026 (pytest tests/ -q --cov=src)")
    table(doc,
          ["Bộ test", "Số test", "Nội dung nổi bật"],
          [
              ["test_crawler_* (2 file)", "130", "Crawl engine, Bing hybrid, allowlist 20 host, dedup, retry"],
              ["test_producer_* (4 file)", "71", "7 nguồn dữ liệu, RSS 24 feed, HN, YouTube, edge case"],
              ["test_nlp_* (4 file)", "68", "NLP service, đa ngôn ngữ, client, thread-safety, ONNX thread-pin"],
              ["test_dashboard_server", "48", "REST /api/stats, KPI theo khoảng, lọc nguồn, phân trang"],
              ["test_security", "46", "SSRF, WS auth, path traversal, rate limit, input caps"],
              ["test_spark_* (2 file)", "44", "Spark processor + real-module (pyspark stub)"],
              ["test_base_producer", "33", "StatsTracker, factory, send, shutdown, record builder"],
              ["test_analyze_* (2 file)", "27", "Analyzer server + pipeline phân tích Reddit"],
              ["test_ml_train_pipeline", "24", "Pipeline huấn luyện (pyspark stub)"],
              ["test_integration_app", "15", "Dashboard HTTP+WS thật + fake-ES qua socket thật; tìm 3 bug sản xuất"],
              ["test_batch_analysis", "12", "Batch pipeline tổng hợp ngày"],
              ["5 file còn lại", "38", "Alerting, Streamlit, demo Reddit, browser fetch, tiền xử lý"],
              ["TỔNG (25 file)", "556 test · 548 đạt · 8 bỏ qua", "Coverage 84% trên src"],
          ],
          widths=[5.4, 4.4, 6.2], align_center_cols={1})
    body(doc,
         "15 test integration chạy server dashboard thật + Elasticsearch giả trong tiến trình, qua socket "
         "thật trên cổng ephemeral (chạy song song được với demo đang giữ cổng). Nhờ đó phát hiện và sửa 3 "
         "bug sản xuất thật (commit d65f064): (1) WS handshake từ chối mọi token hợp lệ do key header bị hạ chữ thường; "
         "(2) lệnh crawl trả str thay vì dict khiến mọi lệnh crawl fail; (3) demo_fake_es import .env "
         "gây nhiễu biến môi trường toàn tiến trình.")

    h2(doc, "5.2 Thí nghiệm dữ liệu thật")
    add_image(doc, chart_youtube(), width_cm=14.0)
    caption(doc, "Hình 5.2 — Kết quả phân tích 2.000 bình luận YouTube (scripts/analyze_youtube.py)")
    table(doc,
          ["Thí nghiệm", "Kết quả", "Nguồn kiểm chứng"],
          [
              ["YouTube — 2.000 bình luận bài Sơn Tùng “COME MY WAY”", "45,8% POS · 45,0% NEU · 9,3% NEG · 76% tiếng Việt", "docs/STATUS.md:119-120 (scripts/analyze_youtube.py)"],
              ["PhoBERT trên comment Sơn Tùng MTP", "6/6 kiểm chứng thủ công trên 6 comment (không phải test tự động)", "docs/STATUS.md:85-86"],
              ["Benchmark crawl Reddit qua trình duyệt DOM (Playwright)", "50/50 thread thành công (bản clean); retry botwall ~30 phút", ".benchmark/results.clean.jsonl"],
              ["Reddit dual-path benchmark nội bộ", "1.218 comment thu thập được (50/50 ok, 4 subreddit)", ".benchmark/results.clean.jsonl"],
              ["Dataset VN tự thu thập", "20.822 thô → 6.186 đã cân bằng (2.062/lớp)", "data/vn/"],
              ["Kafka SCRAM end-to-end", "Login 2 listener, produce → offset 0→5, consume lại OK", "STATUS.md 29/08/2026"],
              ["Spark batch trên boot stack", "Batch 2602, ~94 nghìn bản ghi, 20 bản ghi/lô/5 giây", "STATUS.md"],
          ],
          widths=[6.4, 5.6, 4.0])

    h2(doc, "5.3 Hiệu năng (thiết kế và đo được)")
    table(doc,
          ["Thành phần", "Thông số", "Bản chất"],
          [
              ["Kafka producer", "~15.000 msg/s", "Thiết kế (single node)"],
              ["Spark streaming", "~10.000 msg/s · ~500ms/micro-batch", "Thiết kế (target)"],
              ["FastAPI NLP", "~500 req/s · ~10 ms/req (VADER path)", "Thiết kế"],
              ["ES → dashboard", "< 1s (đường nóng)", "Thiết kế + đo ban đầu"],
              ["WebSocket push", "2 giây/lần", "Thực thi thật"],
              ["Spark batch ghi ES", "~4 rec/s (Batch 2602: 20 rec/batch/5s)", "Đo thật 29/08/2026"],
              ["Micro-batch NLP ONNX", "0,6 s/lượt ở quota 0,5 CPU (25,8s → 1,2s@2t → 0,6s@1t)", "Đo thật"],
          ],
          widths=[4.6, 7.4, 4.0])
    callout(doc, "Đọc số liệu đúng:",
            "Con số 10K msg/s (Spark) và 15K msg/s (Kafka producer) là MỤC TIÊU thiết kế đơn node, "
            "không phải throughput đã đo trong điều kiện demo. Số đo thực tế thấp hơn do rate limit nguồn. "
            "Hai số đo thật duy nhất trong bảng: Spark batch ghi ES 20 rec/batch/5s và micro-batch NLP ONNX "
            "0,6 s/lượt sau khi pin số thread theo quota container.",
            fill="FCE4D6", title_color=ACCENT)

    h2(doc, "5.4 Xác minh độc lập")
    body(doc,
         "Báo cáo VERIFY-REPORT (29/08/2026) thực hiện quy trình deep-research 103 agent, trích 96 claims, "
         "chọn 25 claim rồi chốt qua phản biện độc lập: 24 được xác nhận, 1 bị bác (con số coverage 85% "
         "từng đưa trên badge đã bị bác; sau khi đo lại, báo cáo này ghi 84%). Kết luận: kiến trúc Lambda "
         "“đúng chuẩn, khớp pattern tham chiếu”; các lỗ hổng còn lại nằm ở lớp security/ops và đã được "
         "đóng theo hợp đồng SECURITY-CONTRACT.")


def build_ch6(doc):
    h1(doc, "CHƯƠNG 6 — KẾT LUẬN & HƯỚNG PHÁT TRIỂN")

    h2(doc, "6.1 Kết quả đã đạt")
    numbered(doc, "Hệ thống Lambda chạy thật trên 1 VM: 7 producer + crawler → Kafka SCRAM → Spark 5s → ES/HDFS → dashboard WebSocket 2s, public qua https://sentiment.caphesuachua.blog.")
    numbered(doc, "NLP đa ngôn ngữ trung thực: PhoBERT (VN), XLM-R/VADER (EN), NEUTRAL cho ngôn ngữ không-La-tinh; 6/6 minh chứng VN, 45,8% POS trên 2.000 comment YouTube.")
    numbered(doc, "Chất lượng kiểm thử: 548/556 pass (98,6%), coverage 84% src, 46/46 security, 15/15 integration — tìm và sửa 3 bug sản xuất thật.")
    numbered(doc, "An toàn theo hợp đồng: Kafka SCRAM live-verified, ES auth mặc định bật, failOnDataLoss + offset validation, SSRF/WS-auth/path-traversal đều có regression test.")
    numbered(doc, "Vận hành có bằng chứng: benchmark Reddit 50/50, xác minh độc lập 24/25 claims, giám sát Prometheus/Grafana/Alertmanager đầy đủ.")

    h2(doc, "6.2 Giới hạn thành thật")
    bullet(doc, "Kafka 1 broker — điểm hỏng đơn (SPOF); replication 1; scale 3 broker là roadmap P2.")
    bullet(doc, "At-least-once + sink idempotent, KHÔNG tuyên bố exactly-once.")
    bullet(doc, "Chưa fine-tune XLM-R/PhoBERT trên corpus của nhóm (không có GPU; ~8h/epoch CPU) — đang dùng model pre-finetuned; script nlp/finetune/ đã sẵn sàng.")
    bullet(doc, "Chưa export ONNX model tiếng Việt do thiếu RAM tại thời điểm thử (script export vn onnx đã sẵn sàng, phương án dự phòng vẫn chạy).")
    bullet(doc, "Chưa đo accuracy/F1 so sánh TF-IDF vs PhoBERT trên cùng tập đánh giá.")
    bullet(doc, "10.000 msg/s là mục tiêu thiết kế; số đo thực tế thấp hơn nhiều do giới hạn tần suất của nguồn thật.")
    bullet(doc, "Chưa có Testcontainers integration test cho Spark/ES cluster thật; frontend chưa có Vitest.")

    h2(doc, "6.3 Hướng phát triển")
    table(doc,
          ["Hướng", "Hành động cụ thể", "Giá trị mang lại"],
          [
              ["Huấn luyện mô hình", "Fine-tune XLM-R/PhoBERT trên data/vn/ (6.186 mẫu) qua GPU; export ONNX int8", "Đo được accuracy/F1; giảm phụ thuộc model ngoài"],
              ["Mở rộng nguồn", "Thêm nguồn TikTok/X comment, RSS tiếng Việt chuyên ngành", "Đa dạng corpus, tăng giá trị nghiệp vụ"],
              ["Tăng chịu lỗi", "Kafka 3 broker + replication 2, ES 2 node", "Bỏ SPOF, nâng availability"],
              ["Kiểm thử hồi quy", "Testcontainers cho Spark/ES; Vitest cho frontend", "Phủ đường thật, tăng tự tin khi refactor"],
              ["Hiệu năng", "Load test pipeline end-to-end, đo lại throughput thật rồi mới công bố", "Thay “target” bằng “đã đo”"],
              ["Phát triển", "KRaft khi Kafka 4.x (bỏ ZooKeeper); secrets manager thay .env", "Bắt kịp bản upstream, siết secret"],
          ],
          widths=[3.6, 7.4, 5.0])

    h2(doc, "6.4 Đánh giá tổng thể")
    body(doc,
         "Với phạm vi một đồ án tốt nghiệp, hệ thống đã đạt trạng thái “đủ tốt để gọi là một hệ thống”: "
         "có kiến trúc chuẩn, số liệu đo được, kiểm thử và xác minh độc lập, vận hành công khai qua tên "
         "miền riêng, và danh sách giới hạn được nêu thẳng thắn. Các mục còn lại (fine-tune, load test, "
         "cluster nhiều node) thuộc lộ trình phát triển sau tốt nghiệp chứ không phải những gì bị che giấu.")
    page_break(doc)


def build_appendix(doc):
    h1(doc, "PHỤ LỤC")

    h2(doc, "Phụ lục A — Bảng API chính")
    table(doc,
          ["Endpoint", "Method", "Mô tả"],
          [
              ["/api/stats?range=&q=", "GET", "KPI cảm xúc theo khoảng thời gian (1m…all) + từ khóa"],
              ["/api/comments?limit=&sentiment=", "GET", "Danh sách bình luận (limit 1..500)"],
              ["/api/search?q=", "GET", "Tìm full-text + stats + comments"],
              ["/api/scores · /api/trend", "GET", "Phân phối điểm 7 bucket / chuỗi thời gian"],
              ["/api/analyze (analyzer :8010)", "POST", "Phân tích on-demand YouTube/Reddit/text (X-Analyzer-Token)"],
              ["/api/clear (analyzer)", "POST", "Xóa dữ liệu theo yêu cầu từ dashboard"],
              ["ws://… (WebSocket)", "WS", "Push 2s: stats + comments + anomaly; nhận lệnh crawl"],
              ["/predict · /batch_predict (NLP :8000)", "POST", "Chấm điểm 1 hoặc ≤1000 văn bản"],
              ["/health · /metrics (NLP, alerting)", "GET", "Sức khỏe + Prometheus metrics"],
          ],
          widths=[6.4, 2.2, 7.4], align_center_cols={1})

    h2(doc, "Phụ lục B — Danh mục công nghệ")
    table(doc,
          ["Nhóm", "Công nghệ"],
          [
              ["Streaming & lưu trữ", "Apache Kafka 7.3 (Confluent), Apache Spark 3.3.0 Structured Streaming, HDFS 3.2.1, Elasticsearch 8.12, Schema Registry"],
              ["NLP / ML", "PhoBERT (wonrax), XLM-R ONNX Runtime, VADER, underthesea, phân loại ngôn ngữ bằng heuristic (tùy chọn fastText), Spark MLlib (TF-IDF, LR, SVM, NB)"],
              ["Ứng dụng", "Python 3.10+ (FastAPI, asyncio), React 18 + TypeScript + Vite + Recharts, Streamlit (biến thể)"],
              ["Hạ tầng & vận hành", "Docker Compose v2, Caddy 2.7, Cloudflare Tunnel, Prometheus, Grafana, Alertmanager, cAdvisor"],
              ["Bảo mật & QA", "SASL/SCRAM-SHA-512, xpack.security, gitleaks, pytest (556), Playwright (benchmark DOM)"],
          ],
          widths=[3.6, 12.4])

    h2(doc, "Phụ lục C — Cấu trúc thư mục mã nguồn")
    body(doc,
         "src/producers/ (base + 7 nguồn) · src/processing/ (spark_processor, batch_analysis, "
         "ml_train_pipeline, nlp_client) · src/dashboard/ (realtime_server + frontend/) · "
         "src/crawler/ (crawler_service, search_crawler, web_scraper) · src/alerting/ · "
         "nlp/ (sentiment_service, preprocess, language_router, fallback, model_loader, finetune/) · "
         "scripts/ (bootstrap_kafka_security, validate_kafka_offsets, analyze_server, es_backup…) · "
         "docker/ · monitoring/ · schemas/ · tests/ · docs/.", first_indent=True)

    h2(doc, "Phụ lục D — Tài liệu tham chiếu trong dự án")
    bullet(doc, "docs/ARCHITECTURE.md — kiến trúc Lambda, sơ đồ luồng dữ liệu.")
    bullet(doc, "docs/API.md — tham chiếu REST/WebSocket/NLP.")
    bullet(doc, "docs/SECURITY-CONTRACT.md + docs/VERIFY-REPORT.md — hợp đồng bảo mật và báo cáo xác minh 103-agent.")
    bullet(doc, "docs/STATUS.md — trạng thái trung thực, số đo 22/09/2026, giới hạn, block.")
    bullet(doc, "docs/DEPLOYMENT.md, docs/RUNBOOK.md, QUICKSTART.md — triển khai và vận hành.")
    bullet(doc, "docs/presentation/* — slide thuyết trình & script lời dẫn bảo vệ đồ án.")

    sp = doc.add_paragraph(); sp.paragraph_format.space_before = Pt(30); sp.clear()
    t = doc.add_table(rows=2, cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    c00, c01, c10, c11 = t.rows[0].cells[0], t.rows[0].cells[1], t.rows[1].cells[0], t.rows[1].cells[1]
    left = c00.merge(c10)
    right = c01.merge(c11)
    for cell, lines in (
        (left, [("NHÓM NGHIÊN CỨU", True), ("", False),
                ("Nguyễn Lưu Nhật Minh", False),
                ("Bùi Mạnh Sang", False),
                ("Hồng Huy Vinh", False),
                ("Huỳnh Thị Tuyết Nhân", False)]),
        (right, [("GIẢNG VIÊN HƯỚNG DẪN", True), ("", False),
                 ("ThS. Nguyễn Hồ Duy Trí", False), ("", False), ("", False), ("", False)]),
    ):
        first = True
        for text, bold in lines:
            p = cell.paragraphs[0] if first else cell.add_paragraph()
            first = False
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(3)
            style_run(p.add_run(text), size=12.5, bold=bold,
                      color=NAVY if bold else None,
                      font=HEAD_FONT if bold else BODY_FONT)


# ═══════════════════════════════════════════════════════════════════════════

def build_tail(doc):
    """Tài liệu tham khảo + Phân công nhóm — đặt sau Phụ lục theo quy ước báo cáo."""
    page_break(doc)
    h1(doc, "TÀI LIỆU THAM KHẢO")
    # Mỗi mục đã được tra cứu lại từ nguồn sơ cấp (Crossref / arXiv / doi.org /
    # GitHub API) trước khi ghi vào báo cáo — không dùng trích dẫn suông đoán.
    refs = [
        "Shapira G., Palino T., Sivaram R. và Petty K. (2021). Kafka: The Definitive Guide: "
        "Real-Time Data and Stream Processing at Scale (ấn thức 2). O’Reilly Media. "
        "ISBN 9781492043089.",
        "Zaharia M., Xin R. S., Wendell P., Das T., Armbrust M. và cộng sự (2016). Apache Spark. "
        "Communications of the ACM, 59(11), 56–65. https://doi.org/10.1145/2934664",
        "Lan Z., Chen M., Goodman S., Gimpel K., Sharma P. và Soricut R. (2019). ALBERT: A "
        "Lite BERT for Self-supervised Learning of Language Representations. "
        "arXiv preprint arXiv:1909.11942.",
        "Nguyen D. Q. và Nguyen A. T. (2020). PhoBERT: Pre-trained Language Models for Vietnamese. "
        "Findings of EMNLP 2020, tr. 1037–1042. https://doi.org/10.18653/v1/2020.findings-emnlp.92 "
        "(bản preprint: arXiv:2003.00744).",
        "Hutto C. J. và Gilbert E. (2014). VADER: A Parsimonious Rule-Based Model for Sentiment "
        "Analysis of Social Media Text. ICWSM 2014, tr. 216–225. "
        "https://doi.org/10.1609/icwsm.v8i1.14550",
        "Devlin J., Chang M.-W., Lee K. và Toutanova K. (2019). BERT: Pre-training of Deep "
        "Bidirectional Transformers for Language Understanding. NAACL-HLT 2019, tr. 4171–4186. "
        "https://doi.org/10.18653/v1/N19-1423",
        "Joulin A., Grave E., Bojanowski P. và Mikolov T. (2016). Bag of Tricks for Efficient Text "
        "Classification. arXiv preprint arXiv:1607.01759. (Nguồn phát triển của bộ phân loại "
        "ngôn ngữ fastText mà hệ thống dùng làm tùy chọn).",
        "Codd E. F. (1970). A Relational Model of Data for Large Shared Data Banks. "
        "Communications of the ACM, 13(6), 377–387. https://doi.org/10.1145/362384.362685",
        "Fielding R. và Reschke J. (Eds.) (2014). Hypertext Transfer Protocol (HTTP/1.1): Semantics "
        "and Content. RFC 7231, IETF. https://www.rfc-editor.org/rfc/rfc7231",
        "Gitleaks. (2018). Gitleaks — phát hiện bí mật cứng trong kho Git. "
        "https://github.com/gitleaks/gitleaks (truy cập 26/09/2026).",
        "Apache Software Foundation. Tài liệu Apache Kafka 3.3. "
        "https://kafka.apache.org/33/getting-started/introduction/ (truy cập 26/09/2026).",
        "Nguyễn Lưu Nhật Minh, Bùi Mạnh Sang, Hồng Huy Vinh và Huỳnh Thị Tuyết Nhân (2026). "
        "Tài liệu nội bộ của dự án: docs/ARCHITECTURE.md, docs/STATUS.md, "
        "docs/SECURITY-CONTRACT.md, docs/VERIFY-REPORT.md và mã nguồn "
        "trong kho Git của nhóm.",
    ]
    for i, r in enumerate(refs, 1):
        p_ = doc.add_paragraph()
        p_.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p_.paragraph_format.left_indent = Cm(1.2)
        p_.paragraph_format.first_line_indent = Cm(-1.2)
        p_.paragraph_format.space_after = Pt(6)
        style_run(p_.add_run(f"[{i}] {r}"), size=12, font=BODY_FONT)
    page_break(doc)

    h1(doc, "PHÂN CÔNG THỰC HIỆN")
    table(doc, ["Họ và tên", "Mã số", "Phần việc phụ trách"],
          [["Nguyễn Lưu Nhật Minh", "23730190",
            "Kiến trúc Lambda, tầng tốc độ Kafka và tầng phân tích Spark Streaming"],
           ["Bùi Mạnh Sang", "23730221",
            "Crawler và bộ thu thập dữ liệu từ các nguồn mạng xã hội, RSS và báo chí"],
           ["Hồng Huy Vinh", "23730224",
            "Dịch vụ phân tích cảm xúc, mô hình học sâu, ONNX và tinh chỉnh hiệu năng"],
           ["Huỳnh Thị Tuyết Nhân", "22730088",
            "Bảng điều khiển, dịch vụ giám sát, bảo mật, kiểm thử và viết báo cáo"],
           ["Giảng viên hướng dẫn", "—", "ThS. Nguyễn Hồ Duy Trí"]],
          widths=[4.4, 2.4, 8.2])
    caption(doc, "Bảng — Phân công thực hiện đồ án của nhóm")
    body(doc,
         "Các phần viết trong báo cáo được cả nhóm cùng rà soát; mỗi thành viên chịu trách nhiệm "
         "đầy đủ về nội dung mục được phân công ở trên.",
         first_indent=False)


def main():
    print("Rendering charts …")
    chart_pipeline()
    chart_nlp()
    chart_services()
    chart_tests()
    chart_youtube()

    doc = Document()
    setup_styles(doc)
    sec = setup_page(doc)

    # Cover page: no header/footer (different-first-page); page numbering
    # starts at 0 on the cover so LỜI CẢM ƠN renders as "Trang 1".
    sec.different_first_page_header_footer = True
    pg = sec._sectPr.find(qn("w:pgNumType"))
    if pg is None:
        pg = OxmlElement("w:pgNumType")
        sec._sectPr.append(pg)
    pg.set(qn("w:start"), "0")

    core = doc.core_properties
    core.title = ("Báo cáo đồ án — Hệ thống phân tích cảm xúc mạng xã hội thời gian thực "
                  "trên nền tảng Big Data")
    core.author = "Nhóm 23730190 · 23730221 · 23730224 · 22730088"
    core.subject = "Đồ án tốt nghiệp — ThS. Nguyễn Hồ Duy Trí hướng dẫn"
    core.keywords = ("Big Data, phân tích cảm xúc, xử lý ngôn ngữ tự nhiên, phân tích dư luận, "
                     "kiến trúc Lambda, Kafka, Spark, Elasticsearch, PhoBERT, học sâu")
    core.comments = ("Báo cáo đồ án tốt nghiệp — nhóm 23730190, 23730221, 23730224, 22730088. "
                     "Số liệu kiểm thử và thí nghiệm đo ngày 26/09/2026.")
    core.category = "Báo cáo đồ án tốt nghiệp"
    core.last_modified_by = "Nhóm 23730190 · 23730221 · 23730224 · 22730088"
    # python-docx mặc định để mốc 2013-12-23 và mô tả "generated by python-docx".
    _stamp = docx_datetime(2026, 9, 26, 0, 0, 0)
    core.created = _stamp
    core.modified = _stamp
    core.revision = 1

    build_cover(doc)

    # Cover = first page: bound to empty header/footer parts so it stays clean.
    # Body pages (2+) use the running header + page-number footer.
    first_page_blank(doc, sec)
    add_default_header(sec, "BÁO CÁO ĐỒ ÁN TỐT NGHIỆP · PHÂN TÍCH CẢM XÚC MẠNG XÃ HỘI THỜI GIAN THỰC")
    add_default_footer(sec)

    build_tom_tat(doc)
    build_loi_cam_doan(doc)
    build_loi_nhan(doc)
    build_danh_muc_luoi_an(doc)
    build_tu_viet_tat(doc)
    build_ch1(doc)
    build_ch2(doc)
    build_ch3(doc)
    build_ch4(doc)
    build_ch5(doc)
    build_ch6(doc)
    build_appendix(doc)
    build_tail(doc)

    doc.save(OUT)
    print("Wrote:", OUT)
    print("Size :", os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()