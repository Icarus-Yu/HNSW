# -*- coding: utf-8 -*-
"""
Estimate exact Word (.docx) page count strictly following WHU 2024 formatting spec:
- A4 (210mm x 297mm), margins: top 25mm, bottom 20mm, left 25mm, right 20mm -> 165mm x 252mm
- Body text: Songti 12pt (小四), 1.5x line spacing (~8.2mm/line), ~38.5 CJK chars/line
- Headings: H1 黑体小二, H2 黑体四号, H3 黑体小四
- Figures: ~152mm width with actual PNG aspect ratio + caption + spacing
- Tables: 宋体五号 (10.5pt) three-line tables
- Mandatory page break before each section & each chapter
"""
import math
import re
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
CHAP_DIR = ROOT / "thesis" / "chapters"

PAGE_H = 252.0
LINE_H = 9.7          # Calibrated against real Word 16.0 Songti 12pt 1.5x (~26 lines/page)
CHARS_PER_LINE = 37.5


def main():
    files = sorted(CHAP_DIR.glob("*.md"))
    total_cjk = 0
    total_eng = 0
    total_body_pages = 0

    header = f"{'File':<32} {'CJK':>6} {'Eng/Num':>7} {'Tbls':>4} {'Figs':>4} {'Eqs':>3} {'ExactPg':>8} {'WordPg':>6}"
    print(header)
    print("-" * len(header))

    for f in files:
        txt = f.read_text(encoding="utf-8")
        lines = txt.splitlines()
        cjk = len(re.findall(r"[\u4e00-\u9fff]", txt))
        eng = len(re.findall(r"[A-Za-z0-9_.\-+%]+", txt))

        h_mm = 0.0
        n_tbl = 0
        in_tbl = False
        n_fig = 0
        n_eq = 0

        for line in lines:
            s = line.strip()
            if not s or s == "---":
                continue
            if s.startswith("!["):
                n_fig += 1
                m = re.search(r"\(([^)]+)\)", s)
                aspect = 0.48
                if m:
                    p = (f.parent / m.group(1)).resolve()
                    if p.exists():
                        with Image.open(p) as im:
                            aspect = im.height / im.width
                fig_w = 152.0
                h_mm += min(fig_w * aspect, 115.0) + 14.0
                in_tbl = False
            elif s.startswith("|"):
                if not in_tbl:
                    n_tbl += 1
                    in_tbl = True
                    h_mm += 8.0
                if re.match(r"^\|[\s:\-\|]+$", s):
                    continue
                row_cjk = len(re.findall(r"[\u4e00-\u9fff]", s))
                row_eng = len(re.findall(r"[A-Za-z0-9_.\-+%]+", s))
                eff = row_cjk + row_eng * 0.55
                row_lines = max(1, math.ceil(eff / 40.0))
                h_mm += row_lines * 7.2 + 3.0
            else:
                in_tbl = False
                if s.startswith("$$"):
                    n_eq += 1
                    h_mm += 21.0
                elif s.startswith("# "):
                    h_mm += 26.0
                elif s.startswith("## "):
                    h_mm += 18.0
                elif s.startswith("### "):
                    h_mm += 14.0
                else:
                    clean = re.sub(r"[*`\[\]()#>]", "", s)
                    p_cjk = len(re.findall(r"[\u4e00-\u9fff]", clean))
                    p_eng = len(re.findall(r"[A-Za-z0-9_.\-+%]+", clean))
                    eff_chars = p_cjk + p_eng * 0.65 + 2.0
                    n_lines = max(1, math.ceil(eff_chars / CHARS_PER_LINE))
                    h_mm += n_lines * LINE_H + 2.5

        est_p = h_mm / PAGE_H
        if f.name == "ch00_abstract.md":
            ceil_p = 2
        elif f.name == "ch07_references_ack.md":
            ceil_p = 5  # ~4 pages for 35 refs + 1 page ack
        else:
            ceil_p = math.ceil(est_p)
            total_body_pages += ceil_p

        total_cjk += cjk
        total_eng += eng
        print(f"{f.name:<32} {cjk:>6} {eng:>7} {n_tbl:>4} {n_fig:>4} {n_eq:>3} {est_p:>8.2f} {ceil_p:>6}")

    print("-" * len(header))
    print(f"Total CJK chars   : {total_cjk:,} (WHU Science/Eng min requirement: 15,000 chars)")
    print(f"Total Eng/Num tok : {total_eng:,}")
    print(f"Word Count (approx Chinese+Eng): {total_cjk + int(total_eng * 0.5):,}")
    print(f"Front Matter      : 6 pages (封面 1 + 声明 1 + 中文摘要 1 + 英文摘要 1 + 目录 2)")
    print(f"Main Body (Ch1-6) : {total_body_pages} pages (每章另起页)")
    print(f"Back Matter       : 5 pages (35 篇参考文献 ~4 + 致谢 1)")
    print(f"Grand Total Est.  : {6 + total_body_pages + 5} pages (含真实分页留白通常波动 ±2 页 => {6 + total_body_pages + 3}~{6 + total_body_pages + 7} 页)")


if __name__ == "__main__":
    main()
