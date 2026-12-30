# -*- coding: utf-8 -*-
"""
Build the complete Wuhan University Undergraduate Thesis (.docx) strictly following:
- 《武汉大学本科生毕业论文（设计）书写印制规范（2024年版）》
- 《武汉大学本科生毕业论文（设计）参考模板（2024315）.doc》
- 《计算机学院2027届本科毕业论文（设计）实施细则》

Inherits the official Cover Page (including genuine WHU calligraphy logo) and
Declaration/Copyright Page directly from the converted official reference .doc template.
"""
import copy
import re
import sys
from pathlib import Path

import docx
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Mm, Pt, RGBColor

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from latex_to_omml import latex_to_omath

ROOT = SCRIPT_DIR.parents[1]
CHAP_DIR = ROOT / "thesis" / "chapters"
FIG_DIR = ROOT / "thesis" / "figures"
OUT_DOCX = ROOT / "thesis" / "面向静态图向量索引的主存储重排与缓存感知邻居副本选择研究_v1.1.docx"
TEMPLATE_DOCX = Path(
    r"C:\Users\26924\.gemini\antigravity\brain\5c85676b-fc8f-452d-8ea4-5fac92eec31b\scratch\whu_template_ref.docx"
)

THESIS_TITLE_CN = "面向静态图向量索引的主存储重排与缓存感知邻居副本选择研究"
COVER_METADATA = {
    "张 某 某": "【请填姓名】",
    "2020********": "【请填学号】",
    "哲    学": "计算机科学与技术",
    "哲学学院": "计算机学院",
    "李    某": "【请填导师】",
}
COVER_DATE = "二〇二七年五月"


# ---------------------------------------------------------------------------
# Low-level XML & Font Helpers
# ---------------------------------------------------------------------------
def set_run_fonts(run, cn_font="宋体", en_font="Times New Roman", size_pt=12.0,
                  bold=False, italic=False, superscript=False, color_rgb=(0, 0, 0)):
    run.bold = bold
    run.italic = italic
    run.font.superscript = superscript
    run.font.size = Pt(size_pt)
    run.font.name = en_font
    run.font.color.rgb = RGBColor(*color_rgb)
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), en_font)
    rFonts.set(qn("w:hAnsi"), en_font)
    rFonts.set(qn("w:cs"), en_font)
    rFonts.set(qn("w:eastAsia"), cn_font)


def format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5,
                first_line_pt=24.0, left_indent_pt=0.0, hanging_pt=0.0,
                space_before_pt=0.0, space_after_pt=0.0,
                keep_with_next=False, keep_together=False,
                page_break_before=False, outline_level=None):
    pf = p.paragraph_format
    pf.alignment = align
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = line_spacing
    pf.space_before = Pt(space_before_pt)
    pf.space_after = Pt(space_after_pt)
    pf.left_indent = Pt(left_indent_pt)
    if hanging_pt > 0:
        pf.first_line_indent = Pt(-hanging_pt)
    elif first_line_pt > 0:
        pf.first_line_indent = Pt(first_line_pt)
    else:
        pf.first_line_indent = Pt(0)
    pf.keep_with_next = keep_with_next
    pf.keep_together = keep_together
    pf.page_break_before = page_break_before

    pPr = p._element.get_or_add_pPr()
    # Disable snapToGrid distortion on exact 1.5x line spacing if needed, keep clean CJK kerning
    if outline_level is not None:
        ol = pPr.find(qn("w:outlineLvl"))
        if ol is None:
            ol = OxmlElement("w:outlineLvl")
            pPr.append(ol)
        ol.set(qn("w:val"), str(outline_level))


def normalize_whu_numbering(text):
    """Convert hyphenated Fig/Table/Algo/Formula references in prose to official WHU dot format."""
    # 图 2-1 -> 图 2.1, 表 5-2 -> 表 5.2, 算法 3-1 -> 算法 3.1
    text = re.sub(r"(图|表|算法)\s*(\d+)-(\d+)", r"\1 \2.\3", text)
    # （式 4-7） -> （公式（4.7））
    text = re.sub(r"（公?式\s*(\d+)-(\d+)）", r"（公式（\1.\2））", text)
    # 式 (4-5) / 公式 (4-5) -> 公式（4.5）
    text = re.sub(r"(?:公?式)\s*[\(（](\d+)-(\d+)[\)）]", r"公式（\1.\2）", text)
    # 与 (4-5) / –(4-11) -> 与（4.5） / –（4.11）
    text = re.sub(r"([与和–—-])\s*[\(（](\d+)-(\d+)[\)）]", r"\1（\2.\3）", text)
    return text


# ---------------------------------------------------------------------------
# Inline Markdown + Math + Superscript Citation Renderer
# ---------------------------------------------------------------------------
INLINE_TOKEN_RE = re.compile(
    r"(`[^`\n]+`|\$\$[^$]+\$\$|\$[^$\n]+\$|\*\*(?:[^*`\n]|`[^`\n]+`)+\*\*|\*[^*`\n]+\*|(?<!文献)\[\d+(?:[-,，]\s*\d+)*\])"
)


def append_rich_text(p, text, cn_font="宋体", en_font="Times New Roman",
                     size_pt=12.0, base_bold=False, normalize_nums=True):
    if normalize_nums:
        text = normalize_whu_numbering(text)

    parts = INLINE_TOKEN_RE.split(text)
    for part in parts:
        if not part:
            continue
        if part.startswith("$") and part.endswith("$"):
            latex = part.strip("$").strip()
            omath = latex_to_omath(latex, font_size_pt=size_pt)
            p._element.append(omath)
        elif part.startswith("`") and part.endswith("`"):
            code_txt = part[1:-1]
            r = p.add_run(code_txt)
            set_run_fonts(r, cn_font=cn_font, en_font=en_font,
                          size_pt=size_pt, bold=base_bold)
        elif part.startswith("**") and part.endswith("**"):
            inner = part[2:-2]
            # Recursively render inner in case bold contains math or code
            append_rich_text(p, inner, cn_font=cn_font, en_font=en_font,
                             size_pt=size_pt, base_bold=True, normalize_nums=False)
        elif part.startswith("*") and part.endswith("*"):
            inner = part[1:-1]
            r = p.add_run(inner)
            set_run_fonts(r, cn_font=cn_font, en_font=en_font,
                          size_pt=size_pt, bold=base_bold, italic=True)
        elif re.match(r"^\[\d+(?:[-,，]\s*\d+)*\]$", part):
            r = p.add_run(part)
            set_run_fonts(r, cn_font=cn_font, en_font="Times New Roman",
                          size_pt=size_pt, bold=False, superscript=True)
        else:
            r = p.add_run(part)
            set_run_fonts(r, cn_font=cn_font, en_font=en_font,
                          size_pt=size_pt, bold=base_bold)


# ---------------------------------------------------------------------------
# Template Cover & Declaration Preparation
# ---------------------------------------------------------------------------
def prepare_official_cover_and_declaration(doc):
    """
    Keep children 00..20 (official Cover Page + Declaration/Copyright Page) from
    whu_template_ref.docx, populate thesis title/college/date, strip red template hints,
    and remove sample body children 21..end (preserving final sectPr).
    """
    body = doc._body._body

    # 1. Clean & populate Cover Table (Table 0)
    t0 = doc.tables[0]
    # Trim excess empty 26pt spacer paragraphs in Cover Row 2 & Row 3 so 2-line title keeps date on Page 1
    r2_cell = t0.rows[2].cells[0]
    r2_empty = [p._element for p in r2_cell.paragraphs if not p.text.strip()]
    for pe in r2_empty[:2]:
        r2_cell._tc.remove(pe)
    r3_cell = t0.rows[3].cells[0]
    empty_p_els = [p._element for p in r3_cell.paragraphs if not p.text.strip()]
    for pe in empty_p_els[:5]:
        r3_cell._tc.remove(pe)

    for p_el in t0._element.xpath('.//*[local-name()="p"]'):
        full_txt = "".join(p_el.xpath('.//*[local-name()="t"]/text()'))
        if not full_txt.strip():
            continue
        if "论文题目" in full_txt:
            # Replace with official thesis title (楷体一号 26pt, 居中, 黑色)
            for r_el in list(p_el.xpath('./*[local-name()="r"]')):
                p_el.remove(r_el)
            p_obj = docx.text.paragraph.Paragraph(p_el, doc)
            p_obj.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p_obj.add_run(THESIS_TITLE_CN)
            set_run_fonts(r, cn_font="楷体", en_font="Times New Roman", size_pt=26.0, bold=False)
        elif "（宋体四号，居中）" in full_txt and "二〇" not in full_txt:
            parent_el = p_el.getparent()
            if parent_el is not None and len(parent_el.xpath('./*[local-name()="p"]')) > 1:
                parent_el.remove(p_el)
            else:
                for r_el in list(p_el.xpath('./*[local-name()="r"]')):
                    p_el.remove(r_el)
        elif "二〇二" in full_txt:
            for r_el in list(p_el.xpath('./*[local-name()="r"]')):
                p_el.remove(r_el)
            p_obj = docx.text.paragraph.Paragraph(p_el, doc)
            p_obj.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p_obj.add_run(COVER_DATE)
            set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=14.0, bold=False)
        else:
            for key, val in COVER_METADATA.items():
                if key in full_txt:
                    for r_el in list(p_el.xpath('./*[local-name()="r"]')):
                        p_el.remove(r_el)
                    p_obj = docx.text.paragraph.Paragraph(p_el, doc)
                    p_obj.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    r = p_obj.add_run(val)
                    set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=14.0, bold=False)
                    break

    # 2. Remove sample body elements after index 20 (except final w:sectPr),
    #    and strip the two red "(黑体小二号，居中)" hint paragraphs on Declaration page (indices 5 and 14)
    children = list(body)
    for idx in range(len(children) - 1, -1, -1):
        ch = children[idx]
        tag = ch.tag.split("}")[-1]
        if tag == "sectPr":
            continue
        if idx >= 21:
            body.remove(ch)
        elif idx in (5, 14):
            txt = "".join(ch.itertext())
            if "黑体小二号" in txt:
                body.remove(ch)
        elif idx == 4 and "原创性声明" in "".join(ch.itertext()):
            p_decl = docx.text.paragraph.Paragraph(ch, doc)
            p_decl.paragraph_format.page_break_before = True

    # Ensure Cover & Declaration footers have NO page numbers
    for sec_idx in range(min(2, len(doc.sections))):
        sec = doc.sections[sec_idx]
        sec.header.is_linked_to_previous = False
        sec.footer.is_linked_to_previous = False
        clear_container(sec.header)
        clear_container(sec.footer)


def clear_container(hdr_or_ftr):
    el = hdr_or_ftr._element
    for ch in list(el):
        el.remove(ch)
    p = OxmlElement("w:p")
    el.append(p)


# ---------------------------------------------------------------------------
# Headers, Footers, Page Numbering & TOC Field
# ---------------------------------------------------------------------------
def configure_section_margins(sec):
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.top_margin = Mm(25.4)
    sec.bottom_margin = Mm(25.4)
    sec.left_margin = Mm(28.0)   # >= 25mm per WHU spec
    sec.right_margin = Mm(25.0)  # >= 20mm per WHU spec
    sec.header_distance = Mm(15.0)
    sec.footer_distance = Mm(17.5)


def set_section_page_numbering(sec, fmt="decimal", start=1):
    sectPr = sec._sectPr
    pgNumType = sectPr.find(qn("w:pgNumType"))
    if pgNumType is None:
        pgNumType = OxmlElement("w:pgNumType")
        sectPr.append(pgNumType)
    pgNumType.set(qn("w:fmt"), fmt)
    pgNumType.set(qn("w:start"), str(start))


def set_whu_header(sec, enabled=True):
    sec.header.is_linked_to_previous = False
    clear_container(sec.header)
    if not enabled:
        return
    p = sec.header.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.0
    r = p.add_run("武汉大学本科毕业论文（设计）")
    set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=10.5)
    pPr = p._element.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="6" w:space="3" w:color="000000"/>'
        f'</w:pBdr>'
    )
    pPr.append(pBdr)


def set_whu_footer_pagenum(sec, enabled=True):
    sec.footer.is_linked_to_previous = False
    clear_container(sec.footer)
    if not enabled:
        return
    p = sec.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0

    fld = parse_xml(
        f'<w:fldSimple {nsdecls("w")} w:instr="PAGE">'
        f'  <w:r><w:rPr>'
        f'    <w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>'
        f'    <w:sz w:val="21"/><w:szCs w:val="21"/>'
        f'  </w:rPr><w:t>1</w:t></w:r>'
        f'</w:fldSimple>'
    )
    p._element.append(fld)


def configure_toc_styles(doc):
    """Style TOC 1 / TOC 2 / TOC 3 per WHU 2024 spec (Page 5):
    Chapter titles (incl. 摘要/ABSTRACT/参考文献/致谢): 宋体加粗小四号 (numbers/EN Times New Roman 小四);
    Sub-levels: 宋体小四号, 1.5x line spacing.
    """
    for level, (is_bold, left_pt) in enumerate([(True, 0.0), (False, 18.0), (False, 36.0)], start=1):
        sname = f"toc {level}"
        try:
            st = doc.styles[sname]
        except KeyError:
            try:
                st = doc.styles[f"TOC {level}"]
            except KeyError:
                continue
        st.font.name = "Times New Roman"
        st.font.size = Pt(12)
        st.font.bold = is_bold
        st.font.small_caps = False
        st.font.all_caps = False
        rPr = st._element.get_or_add_rPr()
        for cap_tag in ("w:smallCaps", "w:caps"):
            el_cap = rPr.find(qn(cap_tag))
            if el_cap is not None:
                rPr.remove(el_cap)
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = OxmlElement("w:rFonts")
            rPr.insert(0, rFonts)
        rFonts.set(qn("w:ascii"), "Times New Roman")
        rFonts.set(qn("w:hAnsi"), "Times New Roman")
        rFonts.set(qn("w:eastAsia"), "宋体")
        pf = st.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        pf.line_spacing = 1.5
        pf.left_indent = Pt(left_pt)
        pf.first_line_indent = Pt(0)
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)


def add_toc_field(doc):
    p = doc.add_paragraph()
    format_para(p, align=WD_ALIGN_PARAGRAPH.LEFT, line_spacing=1.5, first_line_pt=0)
    run_begin = p.add_run()
    fldChar1 = parse_xml(r'<w:fldChar %s w:fldCharType="begin"/>' % nsdecls("w"))
    instrText = parse_xml(r'<w:instrText %s xml:space="preserve"> TOC \o "1-3" \h \z \u </w:instrText>' % nsdecls("w"))
    fldChar2 = parse_xml(r'<w:fldChar %s w:fldCharType="separate"/>' % nsdecls("w"))
    run_begin._r.append(fldChar1)
    run_begin._r.append(instrText)
    run_begin._r.append(fldChar2)

    run_placeholder = p.add_run("（目录域将由 Word 自动更新页码）")
    set_run_fonts(run_placeholder, cn_font="宋体", en_font="Times New Roman", size_pt=12.0)

    run_end = p.add_run()
    fldChar3 = parse_xml(r'<w:fldChar %s w:fldCharType="end"/>' % nsdecls("w"))
    run_end._r.append(fldChar3)


# ---------------------------------------------------------------------------
# Three-Line Table, Algorithm Box, Display Equation & Figure Builders
# ---------------------------------------------------------------------------
def set_three_line_table_borders(table):
    tblPr = table._tbl.tblPr
    borders = tblPr.find(qn("w:tblBorders"))
    if borders is not None:
        tblPr.remove(borders)
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        f'  <w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        f'  <w:left w:val="none"/>'
        f'  <w:right w:val="none"/>'
        f'  <w:insideH w:val="none"/>'
        f'  <w:insideV w:val="none"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)


def set_row_bottom_border(row, sz="6"):
    for cell in row.cells:
        tcPr = cell._tc.get_or_add_tcPr()
        tcBorders = tcPr.find(qn("w:tcBorders"))
        if tcBorders is not None:
            tcPr.remove(tcBorders)
        tcBorders = parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'  <w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="000000"/>'
            f'</w:tcBorders>'
        )
        tcPr.append(tcBorders)


def set_row_top_border(row, sz="6"):
    for cell in row.cells:
        tcPr = cell._tc.get_or_add_tcPr()
        tcBorders = tcPr.find(qn("w:tcBorders"))
        if tcBorders is not None:
            tcPr.remove(tcBorders)
        tcBorders = parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'  <w:top w:val="single" w:sz="{sz}" w:space="0" w:color="000000"/>'
            f'</w:tcBorders>'
        )
        tcPr.append(tcBorders)


def set_row_repeat_and_cantsplit(row, is_header=False):
    trPr = row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:cantSplit"))
    if is_header:
        trPr.append(OxmlElement("w:tblHeader"))


def set_cell_margins(cell, top_dxa=70, bottom_dxa=70, left_dxa=85, right_dxa=85):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = parse_xml(
        f'<w:tcMar {nsdecls("w")}>'
        f'  <w:top w:w="{top_dxa}" w:type="dxa"/>'
        f'  <w:bottom w:w="{bottom_dxa}" w:type="dxa"/>'
        f'  <w:left w:w="{left_dxa}" w:type="dxa"/>'
        f'  <w:right w:w="{right_dxa}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    tcPr.append(tcMar)


def protect_table_tokens(text):
    """Prevent Word from breaking inside identifiers, numbers, or signed percentages."""
    # Replace ASCII hyphen inside signed numbers/percentages like (-3.5%) or -13.29%
    text = re.sub(r"(?<=[\(\s^])-(?=\d)", "\u2011", text)
    text = re.sub(r"^-(\d)", "\u2011\\1", text)
    # Replace ASCII hyphen inside alphanumeric identifiers like SIFT-100K, HD960-Uniform, MST-DFS, M3-NG
    text = re.sub(r"(?<=[A-Za-z0-9])-(?=[A-Za-z0-9])", "\u2011", text)
    return text


def compute_table_col_widths_mm(parsed, ncols, caption_text="", total_mm=157.0):
    """Compute fixed column widths (mm) tailored to avoid mid-number or mid-identifier wrapping."""
    cap = caption_text or ""
    if "表 2.1" in cap and ncols == 10:
        return [19.0, 14.5, 17.5, 17.5, 11.0, 14.0, 15.0, 19.0, 13.5, 16.0]
    if "表 3.1" in cap and ncols == 9:
        return [14.5, 15.5, 19.5, 23.0, 15.5, 17.0, 14.5, 19.5, 18.0]
    if "表 3.2" in cap and ncols == 6:
        return [25.0, 29.0, 29.0, 21.0, 26.5, 26.5]
    if "表 4.1" in cap and ncols == 4:
        return [26.0, 42.0, 45.0, 44.0]
    if "表 5.1" in cap and ncols == 7:
        return [23.0, 22.0, 22.0, 22.0, 25.0, 16.0, 27.0]
    if "表 5.2" in cap and ncols == 9:
        return [23.0, 15.5, 16.5, 15.5, 15.5, 15.5, 15.5, 24.5, 15.5]
    if "表 5.3" in cap and ncols == 9:
        return [31.5, 14.0, 11.0, 17.5, 17.5, 11.0, 17.0, 19.5, 18.0]

    # General proportional heuristic by max unbroken segment width per column
    weights = []
    for c_i in range(ncols):
        max_len = 6.0
        for row_data in parsed:
            txt = row_data[c_i] if c_i < len(row_data) else ""
            txt = re.sub(r"<br\s*/?>", "\n", txt, flags=re.I)
            txt = re.sub(r"[`*]", "", txt)
            for line in txt.splitlines():
                # Weight CJK chars as 1.8, ASCII as 1.0
                w_line = sum(1.8 if "\u4e00" <= ch <= "\u9fff" else 1.0 for ch in line.strip())
                max_len = max(max_len, min(w_line, 42.0))
        weights.append(max_len)
    s_w = sum(weights) or 1.0
    return [round(total_mm * w / s_w, 2) for w in weights]


def add_whu_table(doc, caption_text, md_rows):
    """Render caption above table (宋体五号粗体居中) + standard Three-Line Table (五号/宽表小五号)."""
    if caption_text:
        cp = doc.add_paragraph()
        format_para(cp, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.5,
                    first_line_pt=0, space_before_pt=6, space_after_pt=2,
                    keep_with_next=True, keep_together=True)
        append_rich_text(cp, caption_text, cn_font="宋体", en_font="Times New Roman",
                         size_pt=10.5, base_bold=True)

    # Parse markdown table rows + alignments
    parsed = []
    col_aligns = []
    for r_idx, raw in enumerate(md_rows):
        cells = [c.strip() for c in raw.strip().strip("|").split("|")]
        if r_idx == 1 and all(re.match(r"^:?-{2,}:?$", c) for c in cells):
            for c in cells:
                if c.startswith(":") and c.endswith(":"):
                    col_aligns.append(WD_ALIGN_PARAGRAPH.CENTER)
                elif c.endswith(":"):
                    col_aligns.append(WD_ALIGN_PARAGRAPH.RIGHT)
                else:
                    col_aligns.append(WD_ALIGN_PARAGRAPH.LEFT)
            continue
        parsed.append(cells)

    if not parsed:
        return
    ncols = max(len(r) for r in parsed)
    while len(col_aligns) < ncols:
        col_aligns.append(WD_ALIGN_PARAGRAPH.CENTER)

    is_wide = ncols >= 6
    cell_font_pt = 9.0 if is_wide else 10.5
    pad_lr = 28 if ncols >= 9 else (40 if is_wide else 50)
    pad_tb = 45 if is_wide else 65
    col_widths_mm = compute_table_col_widths_mm(parsed, ncols, caption_text=caption_text)
    col_widths_dxa = [int(round(w * 56.6929)) for w in col_widths_mm]
    total_dxa = sum(col_widths_dxa)

    tbl = doc.add_table(rows=len(parsed), cols=ncols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    set_three_line_table_borders(tbl)

    tblPr = tbl._tbl.tblPr
    tblPr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{total_dxa}" w:type="dxa"/>'))
    tblPr.append(parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'))

    # Rebuild tblGrid with exact fixed column widths
    old_grid = tbl._tbl.find(qn("w:tblGrid"))
    if old_grid is not None:
        tbl._tbl.remove(old_grid)
    new_grid = OxmlElement("w:tblGrid")
    for w_dxa in col_widths_dxa:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w_dxa))
        new_grid.append(gc)
    tblPr.addnext(new_grid)

    for r_i, row_data in enumerate(parsed):
        row = tbl.rows[r_i]
        set_row_repeat_and_cantsplit(row, is_header=(r_i == 0))
        for c_i in range(ncols):
            txt = row_data[c_i] if c_i < len(row_data) else ""
            cell = row.cells[c_i]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            tcPr = cell._tc.get_or_add_tcPr()
            old_tcW = tcPr.find(qn("w:tcW"))
            if old_tcW is not None:
                tcPr.remove(old_tcW)
            tcPr.append(parse_xml(f'<w:tcW {nsdecls("w")} w:w="{col_widths_dxa[c_i]}" w:type="dxa"/>'))
            set_cell_margins(cell, top_dxa=pad_tb, bottom_dxa=pad_tb, left_dxa=pad_lr, right_dxa=pad_lr)

            # Split <br /> into separate compact paragraphs inside cell
            sub_lines = re.split(r"<br\s*/?>", txt, flags=re.I)
            p0 = cell.paragraphs[0]
            al = WD_ALIGN_PARAGRAPH.CENTER if r_i == 0 else col_aligns[c_i]
            format_para(p0, align=al, line_spacing=1.12, first_line_pt=0,
                        space_before_pt=0.5, space_after_pt=0.5, keep_with_next=(r_i == 0))
            append_rich_text(p0, protect_table_tokens(sub_lines[0].strip()),
                             cn_font="宋体", en_font="Times New Roman",
                             size_pt=cell_font_pt, base_bold=False)
            for extra in sub_lines[1:]:
                pe = cell.add_paragraph()
                format_para(pe, align=al, line_spacing=1.12, first_line_pt=0,
                            space_before_pt=0, space_after_pt=0.5, keep_with_next=(r_i == 0))
                append_rich_text(pe, protect_table_tokens(extra.strip()),
                                 cn_font="宋体", en_font="Times New Roman",
                                 size_pt=cell_font_pt, base_bold=False)

        if r_i == 0:
            set_row_bottom_border(row, sz="6")
        # Add subtle divider above summary rows in Table 5.2 ("五负载平均")
        if r_i > 0 and row_data and "五负载" in row_data[0] and "平均" in row_data[0]:
            set_row_top_border(row, sz="6")

    # Small spacing paragraph after table
    sp = doc.add_paragraph()
    format_para(sp, align=WD_ALIGN_PARAGRAPH.LEFT, line_spacing=1.0,
                first_line_pt=0, space_before_pt=0, space_after_pt=4)


def add_whu_algorithm_box(doc, title_line, body_lines):
    """Render Algorithm 3.1 / 4.1 as a clean Three-Line Algorithm Table."""
    tbl = doc.add_table(rows=2, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_three_line_table_borders(tbl)
    tbl._tbl.tblPr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="5000" w:type="pct"/>'))

    # Header row: Algorithm Title (keep_with_next=True prevents orphaned title bar at page bottom)
    r0 = tbl.rows[0]
    set_row_repeat_and_cantsplit(r0, is_header=True)
    set_row_bottom_border(r0, sz="6")
    c0 = r0.cells[0]
    set_cell_margins(c0, top_dxa=90, bottom_dxa=90, left_dxa=120, right_dxa=120)
    p0 = c0.paragraphs[0]
    format_para(p0, align=WD_ALIGN_PARAGRAPH.LEFT, line_spacing=1.25, first_line_pt=0, keep_with_next=True)
    clean_title = title_line.strip().strip("*")
    append_rich_text(p0, clean_title, cn_font="宋体", en_font="Times New Roman",
                     size_pt=10.5, base_bold=True)

    # Body row: Input / Output / Steps
    r1 = tbl.rows[1]
    set_row_repeat_and_cantsplit(r1, is_header=False)
    c1 = r1.cells[0]
    set_cell_margins(c1, top_dxa=90, bottom_dxa=100, left_dxa=120, right_dxa=120)
    first = True
    for bl in body_lines:
        if not bl.strip():
            continue
        indent_spaces = len(bl) - len(bl.lstrip(" "))
        s = bl.strip()
        if s.startswith("- "):
            s = "• " + s[2:]
        p = c1.paragraphs[0] if first else c1.add_paragraph()
        first = False
        format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.3,
                    first_line_pt=0, left_indent_pt=indent_spaces * 4.5,
                    space_before_pt=1.5, space_after_pt=1.5)
        append_rich_text(p, s, cn_font="宋体", en_font="Times New Roman", size_pt=10.5)

    sp = doc.add_paragraph()
    format_para(sp, align=WD_ALIGN_PARAGRAPH.LEFT, line_spacing=1.0,
                first_line_pt=0, space_before_pt=0, space_after_pt=4)


def add_whu_display_equation(doc, latex_block):
    """
    WHU Spec Page 8: Formula centered on its own line; number like （3.2） right-aligned at line end.
    Long formulas break BEFORE operator (+, -) so operator starts the continuation line.
    """
    m_tag = re.search(r"\\tag\{([^}]*)\}", latex_block)
    tag_str = ""
    if m_tag:
        raw_tag = m_tag.group(1).strip().replace("-", ".")
        tag_str = f"（{raw_tag}）"
    math_clean = re.sub(r"\\tag\{[^}]*\}", "", latex_block).strip()

    # Check if this is the long 4-term equation (4.5) with multiple \underbrace blocks
    eq_lines = [math_clean]
    if math_clean.count(r"\underbrace") >= 3:
        # Split before the 3rd underbrace's preceding '-' operator per WHU Spec Page 8
        parts = math_clean.split(r"- \underbrace")
        if len(parts) == 4:
            line1 = parts[0] + r"- \underbrace" + parts[1]
            line2 = r"- \underbrace" + parts[2] + r"- \underbrace" + parts[3]
            eq_lines = [line1.strip(), line2.strip()]
    elif r"+ \alpha M_{\text{rep}}(S)" in math_clean:
        # Split long 6-term Eq. (4.10) before '+' operator per WHU Spec Page 8
        idx_split = math_clean.index(r"+ \alpha M_{\text{rep}}(S)")
        eq_lines = [math_clean[:idx_split].strip(), math_clean[idx_split:].strip()]

    tbl = doc.add_table(rows=len(eq_lines), cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    # Borderless layout table
    tblPr = tbl._tbl.tblPr
    tblPr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="none"/><w:bottom w:val="none"/>'
        f'  <w:left w:val="none"/><w:right w:val="none"/>'
        f'  <w:insideH w:val="none"/><w:insideV w:val="none"/>'
        f'</w:tblBorders>'
    ))
    tblPr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="5000" w:type="pct"/>'))

    for idx, eq_l in enumerate(eq_lines):
        row = tbl.rows[idx]
        set_row_repeat_and_cantsplit(row, is_header=False)
        c_math, c_num = row.cells[0], row.cells[1]
        c_math.width = Mm(135)
        c_num.width = Mm(22)
        c_math.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        c_num.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        set_cell_margins(c_math, top_dxa=40, bottom_dxa=40, left_dxa=20, right_dxa=20)
        set_cell_margins(c_num, top_dxa=40, bottom_dxa=40, left_dxa=0, right_dxa=0)

        keep_next_row = (idx < len(eq_lines) - 1)
        pm = c_math.paragraphs[0]
        format_para(pm, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.25,
                    first_line_pt=0, space_before_pt=2, space_after_pt=2,
                    keep_with_next=keep_next_row, keep_together=True)
        font_sz = 10.5 if (len(eq_lines) > 1 or len(eq_l) > 120) else 12.0
        pm._element.append(latex_to_omath(eq_l, font_size_pt=font_sz))

        pn = c_num.paragraphs[0]
        format_para(pn, align=WD_ALIGN_PARAGRAPH.RIGHT, line_spacing=1.25,
                    first_line_pt=0, space_before_pt=2, space_after_pt=2,
                    keep_with_next=keep_next_row, keep_together=True)
        if idx == len(eq_lines) - 1 and tag_str:
            rn = pn.add_run(tag_str)
            set_run_fonts(rn, cn_font="宋体", en_font="Times New Roman", size_pt=12.0)


def add_whu_figure(doc, img_rel_path, caption_line):
    """Embed 300 DPI PNG centered + keep_with_next so image and caption never split across pages."""
    img_name = Path(img_rel_path).name
    img_path = FIG_DIR / img_name
    p_img = doc.add_paragraph()
    format_para(p_img, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.15,
                first_line_pt=0, space_before_pt=6, space_after_pt=3, keep_with_next=True)
    if img_path.exists():
        run_img = p_img.add_run()
        run_img.add_picture(str(img_path), width=Mm(150))

    if caption_line:
        clean_cap = caption_line.lstrip(">").strip()
        # Strip bold markdown markers around 图 X-Y since the entire figure caption is bold 5pt per WHU spec
        clean_cap = clean_cap.replace("**", "")
        p_cap = doc.add_paragraph()
        format_para(p_cap, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.5,
                    first_line_pt=0, space_before_pt=2, space_after_pt=6)
        append_rich_text(p_cap, clean_cap, cn_font="宋体", en_font="Times New Roman",
                         size_pt=10.5, base_bold=True)


# ---------------------------------------------------------------------------
# Section & Chapter Parsers
# ---------------------------------------------------------------------------
def add_chapter_heading(doc, text, is_english=False, page_break=False):
    """Level-1 Heading: 黑体小二号 (18pt) 居中 (or Times New Roman Bold 18pt for ABSTRACT)."""
    # Convert '第 1 章 绪论' -> '1 绪论' per WHU Reference Template
    m = re.match(r"^第\s*(\d+)\s*章\s+(.+)$", text.strip())
    if m:
        text = f"{m.group(1)} {m.group(2).strip()}"

    p = doc.add_paragraph()
    try:
        p.style = doc.styles["Heading 1"]
    except KeyError:
        pass
    format_para(p, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.5,
                first_line_pt=0, space_before_pt=12, space_after_pt=12,
                keep_with_next=True, page_break_before=page_break, outline_level=0)
    r = p.add_run(text)
    if is_english:
        set_run_fonts(r, cn_font="Times New Roman", en_font="Times New Roman",
                      size_pt=18.0, bold=True)
    else:
        set_run_fonts(r, cn_font="黑体", en_font="Times New Roman",
                      size_pt=18.0, bold=False)
    return p


def add_sub_heading(doc, text, level=2):
    """Level-2: 黑体四号 (14pt) 左顶格; Level-3: 黑体小四号 (12pt) 左顶格."""
    p = doc.add_paragraph()
    try:
        p.style = doc.styles[f"Heading {level}"]
    except KeyError:
        pass
    sz = 14.0 if level == 2 else 12.0
    sb = 8.0 if level == 2 else 4.0
    sa = 4.0 if level == 2 else 2.0
    format_para(p, align=WD_ALIGN_PARAGRAPH.LEFT, line_spacing=1.5,
                first_line_pt=0, space_before_pt=sb, space_after_pt=sa,
                keep_with_next=True, outline_level=level - 1)
    clean = normalize_whu_numbering(text.replace("`", ""))
    r = p.add_run(clean)
    set_run_fonts(r, cn_font="黑体", en_font="Times New Roman", size_pt=sz, bold=False)


def render_abstract_and_toc(doc):
    """Render Chinese Abstract (Page I), English ABSTRACT (Page II), and TOC (Page III)."""
    txt = (CHAP_DIR / "ch00_abstract.md").read_text(encoding="utf-8")
    parts = txt.split("# ABSTRACT")
    cn_part = parts[0]
    en_part = parts[1] if len(parts) > 1 else ""

    # 1. Chinese Abstract
    add_chapter_heading(doc, "摘要", is_english=False, page_break=False)
    for line in cn_part.splitlines():
        s = line.strip()
        if not s or s.startswith("# ") or s == "---" or s.startswith("**论文题目**"):
            continue
        if s.startswith("**关键词**"):
            kw = re.sub(r"^\*\*关键词\*\*[：:]\s*", "", s).rstrip("。.;；")
            p = doc.add_paragraph()
            format_para(p, align=WD_ALIGN_PARAGRAPH.LEFT, line_spacing=1.5,
                        first_line_pt=0, space_before_pt=6, space_after_pt=0)
            r1 = p.add_run("关键词：")
            set_run_fonts(r1, cn_font="宋体", en_font="Times New Roman", size_pt=12.0, bold=True)
            r2 = p.add_run(kw)
            set_run_fonts(r2, cn_font="宋体", en_font="Times New Roman", size_pt=12.0, bold=False)
        else:
            p = doc.add_paragraph()
            format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5, first_line_pt=24.0)
            append_rich_text(p, s, cn_font="宋体", en_font="Times New Roman", size_pt=12.0)

    # 2. English ABSTRACT (new page per WHU Spec Page 7: "英文摘要应另起一页")
    p_en_h = add_chapter_heading(doc, "ABSTRACT", is_english=True, page_break=True)
    p_en_h.paragraph_format.space_before = Pt(6)
    p_en_h.paragraph_format.space_after = Pt(8)
    for line in en_part.splitlines():
        s = line.strip()
        if not s or s == "---" or s.startswith("**Title**"):
            continue
        if s.startswith("**Keywords**"):
            kw = re.sub(r"^\*\*Keywords\*\*[：:]\s*", "", s).rstrip("。.;；")
            p = doc.add_paragraph()
            format_para(p, align=WD_ALIGN_PARAGRAPH.LEFT, line_spacing=1.5,
                        first_line_pt=0, space_before_pt=6, space_after_pt=0)
            r1 = p.add_run("Keywords: ")
            set_run_fonts(r1, cn_font="Times New Roman", en_font="Times New Roman", size_pt=12.0, bold=True)
            r2 = p.add_run(kw)
            set_run_fonts(r2, cn_font="Times New Roman", en_font="Times New Roman", size_pt=12.0, bold=False)
        else:
            p = doc.add_paragraph()
            format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5, first_line_pt=24.0)
            append_rich_text(p, s, cn_font="Times New Roman", en_font="Times New Roman", size_pt=12.0)

    # 3. Table of Contents (new page, NOT in outlineLvl so TOC does not list itself)
    p_toc_title = doc.add_paragraph()
    format_para(p_toc_title, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.5,
                first_line_pt=0, space_before_pt=12, space_after_pt=12,
                keep_with_next=True, page_break_before=True, outline_level=None)
    rt = p_toc_title.add_run("目  录")
    set_run_fonts(rt, cn_font="黑体", en_font="Times New Roman", size_pt=18.0, bold=False)
    add_toc_field(doc)


def render_body_chapter(doc, md_path, is_first_chapter=False):
    lines = md_path.read_text(encoding="utf-8").splitlines()
    i = 0
    n = len(lines)
    pending_table_caption = None

    while i < n:
        raw = lines[i]
        s = raw.strip()

        if not s:
            i += 1
            continue

        # Check for Algorithm box: "---" followed by "**算法 X-Y..." until next "---"
        if s == "---":
            j = i + 1
            while j < n and not lines[j].strip():
                j += 1
            if j < n and re.match(r"^\*\*算法\s*\d+[-.]\d+", lines[j].strip()):
                algo_title = lines[j].strip()
                k = j + 1
                algo_body = []
                while k < n and lines[k].strip() != "---":
                    algo_body.append(lines[k])
                    k += 1
                add_whu_algorithm_box(doc, algo_title, algo_body)
                i = k + 1
                continue
            i += 1
            continue

        # Headings
        if s.startswith("# "):
            add_chapter_heading(doc, s[2:].strip(), is_english=False, page_break=(not is_first_chapter))
            i += 1
            continue
        if s.startswith("## "):
            add_sub_heading(doc, s[3:].strip(), level=2)
            i += 1
            continue
        if s.startswith("### "):
            add_sub_heading(doc, s[4:].strip(), level=3)
            i += 1
            continue

        # Display Math $$...$$
        if s.startswith("$$"):
            if s.endswith("$$") and len(s) > 4:
                eq_txt = s[2:-2].strip()
                i += 1
            else:
                buf = [s[2:]]
                i += 1
                while i < n and not lines[i].strip().endswith("$$"):
                    buf.append(lines[i])
                    i += 1
                if i < n:
                    buf.append(lines[i].strip()[:-2])
                    i += 1
                eq_txt = "\n".join(buf).strip()
            add_whu_display_equation(doc, eq_txt)
            continue

        # Table Caption line "**表 X-Y ...**"
        if re.match(r"^\*\*表\s*\d+[-.]\d+", s):
            pending_table_caption = s.strip("*")
            i += 1
            continue

        # Markdown Table
        if s.startswith("|"):
            tbl_lines = []
            while i < n and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i])
                i += 1
            add_whu_table(doc, pending_table_caption, tbl_lines)
            pending_table_caption = None
            continue

        # Figure "![alt](path)" + optional next "> **图 X-Y** ..."
        m_fig = re.match(r"^!\[[^\]]*\]\(([^)]+)\)", s)
        if m_fig:
            img_path = m_fig.group(1)
            j = i + 1
            while j < n and not lines[j].strip():
                j += 1
            cap = ""
            if j < n and lines[j].strip().startswith(">") and "图" in lines[j]:
                cap = lines[j].strip()
                i = j + 1
            else:
                i += 1
            add_whu_figure(doc, img_path, cap)
            continue

        # Table notes / explanatory blockquotes "> *注：...*" or "> **评测口径说明**：..."
        if s.startswith(">"):
            note_txt = s.lstrip(">").strip()
            is_small_note = note_txt.startswith("*注") or note_txt.startswith("注：")
            if note_txt.startswith("*") and note_txt.endswith("*") and not note_txt.startswith("**"):
                note_txt = note_txt[1:-1].strip()
            p = doc.add_paragraph()
            format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
                        line_spacing=1.35 if is_small_note else 1.5,
                        first_line_pt=0.0 if is_small_note else 24.0,
                        space_before_pt=0, space_after_pt=4 if is_small_note else 2)
            append_rich_text(p, note_txt, cn_font="宋体", en_font="Times New Roman",
                             size_pt=10.5 if is_small_note else 12.0)
            i += 1
            continue

        # List items (numbered "1. ..." or bulleted "- ...")
        m_num = re.match(r"^(\d+\.)\s+(.+)$", s)
        m_bul = re.match(r"^[-*]\s+(.+)$", s)
        if m_num:
            indent_spaces = len(raw) - len(raw.lstrip(" "))
            p = doc.add_paragraph()
            if indent_spaces >= 2:
                format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5,
                            first_line_pt=0, left_indent_pt=36.0, hanging_pt=16.0)
            else:
                format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5,
                            first_line_pt=24.0)
            append_rich_text(p, f"{m_num.group(1)} {m_num.group(2)}",
                             cn_font="宋体", en_font="Times New Roman", size_pt=12.0)
            i += 1
            continue
        if m_bul:
            indent_spaces = len(raw) - len(raw.lstrip(" "))
            p = doc.add_paragraph()
            if indent_spaces >= 2:
                format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5,
                            first_line_pt=0, left_indent_pt=36.0, hanging_pt=12.0)
                prefix = "– "
            else:
                format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5,
                            first_line_pt=24.0)
                prefix = "（•）" if False else "• "
            append_rich_text(p, prefix + m_bul.group(1),
                             cn_font="宋体", en_font="Times New Roman", size_pt=12.0)
            i += 1
            continue

        # Standard body paragraph
        p = doc.add_paragraph()
        format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5, first_line_pt=24.0)
        append_rich_text(p, s, cn_font="宋体", en_font="Times New Roman", size_pt=12.0)
        i += 1


def render_references_and_ack(doc):
    """Render References (hanging indent, CN Songti 12pt / EN TNR 12pt, 1.5x) & Acknowledgements."""
    txt = (CHAP_DIR / "ch07_references_ack.md").read_text(encoding="utf-8")
    parts = txt.split("# 致谢")
    ref_part = parts[0]
    ack_part = parts[1] if len(parts) > 1 else ""

    # 1. References (page break)
    add_chapter_heading(doc, "参考文献", is_english=False, page_break=True)
    for line in ref_part.splitlines():
        s = line.strip()
        if not s or s.startswith("# ") or s == "---":
            continue
        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in s)
        p = doc.add_paragraph()
        # WHU Ref Template Page 11: 序号左顶格，回行与首行第一个字（字母）对齐 (~21pt hanging indent)
        format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5,
                    first_line_pt=0, left_indent_pt=21.0, hanging_pt=21.0)
        r = p.add_run(s)
        set_run_fonts(r, cn_font="宋体" if has_cjk else "Times New Roman",
                      en_font="Times New Roman", size_pt=12.0)

    # 2. Acknowledgements (page break, 1 page limit)
    add_chapter_heading(doc, "致谢", is_english=False, page_break=True)
    for line in ack_part.splitlines():
        s = line.strip()
        if not s or s == "---":
            continue
        p = doc.add_paragraph()
        format_para(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line_spacing=1.5, first_line_pt=24.0)
        r = p.add_run(s)
        set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=12.0)


def update_fields_with_word(docx_path: Path):
    """Use installed Microsoft Word COM to add cross-page 续表 captions, populate TOC & PAGE fields, and save."""
    import subprocess
    abs_path = str(docx_path.resolve()).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
$word = $null
$doc = $null
try {{
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open('{abs_path}', $false, $false)
    $doc.Repaginate()

    # Auto-split any cross-page data table and inject '表 X.Y（续）' + repeated header row (no clipboard)
    $contCount = 0
    $tIdx = 1
    while ($tIdx -le $doc.Tables.Count) {{
        $tbl = $doc.Tables.Item($tIdx)
        if ($tbl.Columns.Count -ge 3 -and $tbl.Rows.Count -ge 3) {{
            $prevP = $tbl.Range.Previous(4, 1)
            $capTxt = if ($prevP -ne $null) {{ $prevP.Text.Trim() }} else {{ "" }}
            if ($capTxt -match '^(表\\s*\\d+\\.\\d+)') {{
                $tblLabel = $Matches[1]
                $pFirst = $tbl.Rows.Item(1).Range.Information(1)
                $pLast = $tbl.Rows.Item($tbl.Rows.Count).Range.Information(1)
                if ($pLast -gt $pFirst) {{
                    $splitIdx = -1
                    for ($r = 2; $r -le $tbl.Rows.Count; $r++) {{
                        if ($tbl.Rows.Item($r).Range.Information(1) -gt $pFirst) {{
                            $splitIdx = $r
                            break
                        }}
                    }}
                    if ($splitIdx -ge 2) {{
                        $tbl2 = $tbl.Split($splitIdx)
                        # Format the separating paragraph inserted by Split() as '表 X.Y（续）'
                        $sepRng = $doc.Range($tbl2.Range.Start - 1, $tbl2.Range.Start - 1)
                        $sepRng.InsertBefore($tblLabel + "（续）")
                        $sepPara = $sepRng.Paragraphs.Item(1)
                        $sepPara.Alignment = 1
                        $sepPara.FirstLineIndent = 0
                        $sepPara.LineSpacingRule = 1
                        $sepPara.SpaceBefore = 4
                        $sepPara.SpaceAfter = 2
                        $sepPara.KeepWithNext = -1
                        $sepPara.PageBreakBefore = -1
                        $sepPara.Range.Font.NameFarEast = "宋体"
                        $sepPara.Range.Font.NameAscii = "Times New Roman"
                        $sepPara.Range.Font.Size = 10.5
                        $sepPara.Range.Font.Bold = 1

                        # Insert new header row at top of continuation table and copy FormattedText cell-by-cell
                        $newHdr = $tbl2.Rows.Add($tbl2.Rows.Item(1))
                        $newHdr.HeadingFormat = -1
                        $newHdr.AllowBreakAcrossPages = 0
                        $nCols = $tbl.Columns.Count
                        for ($c = 1; $c -le $nCols; $c++) {{
                            $src = $tbl.Cell(1, $c).Range.Duplicate
                            $src.End = $src.End - 1
                            $dst = $newHdr.Cells.Item($c).Range.Duplicate
                            $dst.End = $dst.End - 1
                            $dst.FormattedText = $src.FormattedText
                        }}
                        # Re-apply crisp three-line borders on both halves
                        $tbl.Rows.Item($tbl.Rows.Count).Borders.Item(-3).LineStyle = 1
                        $tbl.Rows.Item($tbl.Rows.Count).Borders.Item(-3).LineWidth = 12
                        $newHdr.Borders.Item(-1).LineStyle = 1
                        $newHdr.Borders.Item(-1).LineWidth = 12
                        $newHdr.Borders.Item(-3).LineStyle = 1
                        $newHdr.Borders.Item(-3).LineWidth = 6
                        $tbl2.Rows.Item($tbl2.Rows.Count).Borders.Item(-3).LineStyle = 1
                        $tbl2.Rows.Item($tbl2.Rows.Count).Borders.Item(-3).LineWidth = 12

                        $contCount++
                        $doc.Repaginate()
                    }}
                }}
            }}
        }}
        $tIdx++
    }}

    if ($doc.TablesOfContents.Count -ge 1) {{
        $doc.TablesOfContents.Item(1).Update()
    }}
    $doc.Fields.Update() | Out-Null
    $doc.Repaginate()
    if ($doc.TablesOfContents.Count -ge 1) {{
        $doc.TablesOfContents.Item(1).UpdatePageNumbers()
    }}
    $pages = $doc.ComputeStatistics(2)
    $doc.Save()
    Write-Output "WORD_TOC_UPDATED: tocs=$($doc.TablesOfContents.Count) cont_tables=$contCount pages=$pages"
}} finally {{
    if ($doc -ne $null) {{ $doc.Close($false) }}
    if ($word -ne $null) {{
        $word.Quit()
        [System.Runtime.Interopservices.Marshal]::ReleaseComObject($word) | Out-Null
    }}
}}
"""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True, text=True, timeout=120
        )
        if res.returncode == 0:
            print(res.stdout.strip())
        else:
            print(f"Warning: Word COM field update failed (exit {res.returncode}): {res.stderr.strip()}")
    except Exception as exc:
        print(f"Warning: Could not run Word COM field update: {exc}")


def build():
    if not TEMPLATE_DOCX.exists():
        raise FileNotFoundError(f"Converted official template not found: {TEMPLATE_DOCX}")

    doc = docx.Document(str(TEMPLATE_DOCX))
    prepare_official_cover_and_declaration(doc)
    configure_toc_styles(doc)

    # Add a fresh Front Matter section after Declaration so 摘要 starts cleanly on Page 3 (Roman I)
    front_sec = doc.add_section(WD_SECTION.NEW_PAGE)
    configure_section_margins(front_sec)
    set_whu_header(front_sec, enabled=False)
    set_whu_footer_pagenum(front_sec, enabled=True)
    set_section_page_numbering(front_sec, fmt="upperRoman", start=1)

    render_abstract_and_toc(doc)

    # Add Main Body + Back Matter Section (Arabic 1, 2, 3..., WHU Header with single underline)
    body_sec = doc.add_section(WD_SECTION.NEW_PAGE)
    configure_section_margins(body_sec)
    set_whu_header(body_sec, enabled=True)
    set_whu_footer_pagenum(body_sec, enabled=True)
    set_section_page_numbering(body_sec, fmt="decimal", start=1)

    chapter_files = [
        "ch01_introduction.md",
        "ch02_background_prs.md",
        "ch03_graph_reordering.md",
        "ch04_replica_selection.md",
        "ch05_experiments.md",
        "ch06_conclusion.md",
    ]
    for idx, cf in enumerate(chapter_files):
        render_body_chapter(doc, CHAP_DIR / cf, is_first_chapter=(idx == 0))

    render_references_and_ack(doc)

    doc.save(str(OUT_DOCX))
    update_fields_with_word(OUT_DOCX)
    print(f"Successfully generated WHU thesis DOCX: {OUT_DOCX}")


if __name__ == "__main__":
    build()
