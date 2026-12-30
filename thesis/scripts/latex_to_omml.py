# -*- coding: utf-8 -*-
"""
Lightweight, zero-dependency LaTeX math -> Microsoft Word OMML (<m:oMath>) converter.
Covers all LaTeX math constructs used across Chapters 1-6 of the thesis:
fractions, summations with limits, subscripts/superscripts, underbrace, hat/widehat/overline,
ceil/floor/brackets, Greek symbols, relations, operators, and Chinese/English \text{...}.
"""
import re
from lxml import etree

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NSMAP = {"m": M_NS, "w": W_NS}


def m_el(tag, **attrib):
    el = etree.Element(f"{{{M_NS}}}{tag}", nsmap=NSMAP)
    for k, v in attrib.items():
        el.set(f"{{{M_NS}}}{k}", v)
    return el


def w_el(tag, **attrib):
    el = etree.Element(f"{{{W_NS}}}{tag}", nsmap=NSMAP)
    for k, v in attrib.items():
        el.set(f"{{{W_NS}}}{k}", v)
    return el


SYMBOLS = {
    r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\delta": "δ",
    r"\eta": "η", r"\omega": "ω", r"\pi": "π", r"\Delta": "Δ",
    r"\in": "∈", r"\notin": "∉", r"\subseteq": "⊆", r"\emptyset": "∅",
    r"\le": "≤", r"\leq": "≤", r"\ge": "≥", r"\geq": "≥", r"\neq": "≠",
    r"\approx": "≈", r"\sim": "∼", r"\times": "×", r"\cdot": "⋅",
    r"\to": "→", r"\leftarrow": "←", r"\dots": "…", r"\ldots": "…",
    r"\mid": "|", r"\{": "{", r"\}": "}", r"\_": "_",
    r"\lceil": "⌈", r"\rceil": "⌉", r"\lfloor": "⌊", r"\rfloor": "⌋",
    r"\qquad": "    ", r"\quad": "  ", r"\,": " ", r"\ ": " ", r"\;": " ",
}

SIZING_SKIP = {
    r"\left", r"\right", r"\bigl", r"\bigr", r"\Bigl", r"\Bigr",
    r"\big", r"\Big",
}

CALLIGRAPHIC = {
    "N": "𝒩", "P": "𝒫", "E": "ℰ", "O": "𝒪", "V": "𝒱", "G": "𝒢",
}


def make_run(text, normal=False, bold=False, font_size_half_pt=24):
    """Create an <m:r> element. Uses Cambria Math + Songti for CJK characters."""
    r = m_el("r")
    if normal or bold or any("\u4e00" <= ch <= "\u9fff" for ch in text):
        mrPr = m_el("rPr")
        if normal or any("\u4e00" <= ch <= "\u9fff" for ch in text):
            mrPr.append(m_el("nor"))
        if not normal and bold:
            mrPr.append(m_el("sty", val="b"))
        r.append(mrPr)

    wrPr = w_el("rPr")
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in text)
    rFonts = w_el("rFonts")
    rFonts.set(f"{{{W_NS}}}ascii", "Times New Roman" if (normal and not has_cjk) else "Cambria Math")
    rFonts.set(f"{{{W_NS}}}hAnsi", "Times New Roman" if (normal and not has_cjk) else "Cambria Math")
    rFonts.set(f"{{{W_NS}}}eastAsia", "宋体")
    wrPr.append(rFonts)
    if bold:
        wrPr.append(w_el("b"))
    sz = w_el("sz")
    sz.set(f"{{{W_NS}}}val", str(font_size_half_pt))
    szCs = w_el("szCs")
    szCs.set(f"{{{W_NS}}}val", str(font_size_half_pt))
    wrPr.append(sz)
    wrPr.append(szCs)
    r.append(wrPr)

    t = m_el("t")
    t.text = text
    if text.startswith(" ") or text.endswith(" "):
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    r.append(t)
    return r


def tokenize(s):
    tokens = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "\\":
            if i + 1 < n and not s[i + 1].isalpha():
                tokens.append(s[i:i + 2])
                i += 2
            else:
                j = i + 1
                while j < n and s[j].isalpha():
                    j += 1
                tokens.append(s[i:j])
                i = j
        elif ch.isdigit():
            j = i + 1
            while j < n and s[j].isdigit():
                j += 1
            tokens.append(s[i:j])
            i = j
        elif ch in "{}_^":
            tokens.append(ch)
            i += 1
        else:
            tokens.append(ch)
            i += 1
    return tokens


def read_raw_brace_text(s, start_brace_idx):
    """Read raw text inside {...} preserving spaces (used for \\text{...})."""
    depth = 0
    i = start_brace_idx
    out = []
    while i < len(s):
        c = s[i]
        if c == "{" and (i == 0 or s[i - 1] != "\\"):
            if depth > 0:
                out.append(c)
            depth += 1
        elif c == "}" and (i == 0 or s[i - 1] != "\\"):
            depth -= 1
            if depth == 0:
                return "".join(out), i + 1
            out.append(c)
        else:
            out.append(c)
        i += 1
    return "".join(out), i


def preprocess_text_commands(s):
    """Replace \\text{...} with a safe placeholder token list so spaces inside \\text are preserved."""
    text_pool = []
    out = []
    i = 0
    while i < len(s):
        if s.startswith(r"\text", i) and (i + 5 < len(s)) and not s[i + 5].isalpha():
            j = i + 5
            while j < len(s) and s[j].isspace():
                j += 1
            if j < len(s) and s[j] == "{":
                raw, nxt = read_raw_brace_text(s, j)
                raw = raw.replace(r"\_", "_")
                idx = len(text_pool)
                text_pool.append(raw)
                out.append(f" \\TEXTSLOT{{{idx}}} ")
                i = nxt
                continue
        out.append(s[i])
        i += 1
    return "".join(out), text_pool


class Parser:
    def __init__(self, tokens, text_pool, size_hp=24):
        self.toks = tokens
        self.pos = 0
        self.text_pool = text_pool
        self.size_hp = size_hp

    def peek(self):
        return self.toks[self.pos] if self.pos < len(self.toks) else None

    def next(self):
        t = self.peek()
        if t is not None:
            self.pos += 1
        return t

    def parse_group_nodes(self):
        if self.peek() == "{":
            self.next()
            nodes = self.parse_expr(stop_at="}")
            if self.peek() == "}":
                self.next()
            return nodes
        node = self.parse_atom()
        return [node] if node is not None else []

    def wrap_e(self, tag, nodes):
        el = m_el(tag)
        if not nodes:
            el.append(make_run("", normal=True, font_size_half_pt=self.size_hp))
        else:
            for nd in nodes:
                el.append(nd)
        return el

    def parse_atom(self):
        t = self.peek()
        if t is None or t == "}":
            return None
        while t in SIZING_SKIP:
            self.next()
            t = self.peek()
            if t is None or t == "}":
                return None

        self.next()

        if t == "{":
            nodes = self.parse_expr(stop_at="}")
            if self.peek() == "}":
                self.next()
            if len(nodes) == 1:
                return nodes[0]
            # Wrap multi-node group in invisible delimiter or container
            box = m_el("box")
            box.append(self.wrap_e("e", nodes))
            return box

        if t == r"\TEXTSLOT":
            grp = self.parse_group_nodes()
            raw_idx = int("".join(grp[0].itertext()))
            return make_run(self.text_pool[raw_idx], normal=True, font_size_half_pt=self.size_hp)

        if t in (r"\max", r"\min", r"\log", "clamp"):
            name = t.lstrip("\\")
            return make_run(name, normal=True, font_size_half_pt=self.size_hp)

        if t == r"\mathbf":
            grp = self.parse_group_nodes()
            txt = "".join("".join(x.itertext()) for x in grp)
            return make_run(txt, normal=False, bold=True, font_size_half_pt=self.size_hp)

        if t == r"\mathrm":
            grp = self.parse_group_nodes()
            txt = "".join("".join(x.itertext()) for x in grp)
            return make_run(txt, normal=True, font_size_half_pt=self.size_hp)

        if t in (r"\mathrel", r"\mathbin", r"\mathop"):
            grp = self.parse_group_nodes()
            if len(grp) == 1:
                return grp[0]
            box = m_el("box")
            box.append(self.wrap_e("e", grp))
            return box

        if t == r"\mathcal":
            grp = self.parse_group_nodes()
            txt = "".join("".join(x.itertext()) for x in grp).strip()
            mapped = "".join(CALLIGRAPHIC.get(c, c) for c in txt)
            return make_run(mapped, normal=False, font_size_half_pt=self.size_hp)

        if t == r"\frac":
            num = self.parse_group_nodes()
            den = self.parse_group_nodes()
            f = m_el("f")
            f.append(self.wrap_e("num", num))
            f.append(self.wrap_e("den", den))
            return f

        if t in (r"\hat", r"\widehat"):
            base = self.parse_group_nodes()
            acc = m_el("acc")
            accPr = m_el("accPr")
            accPr.append(m_el("chr", val="\u0302"))
            acc.append(accPr)
            acc.append(self.wrap_e("e", base))
            return acc

        if t == r"\overline":
            base = self.parse_group_nodes()
            bar = m_el("bar")
            barPr = m_el("barPr")
            barPr.append(m_el("pos", val="top"))
            bar.append(barPr)
            bar.append(self.wrap_e("e", base))
            return bar

        if t == r"\underbrace":
            base = self.parse_group_nodes()
            sub_nodes = []
            if self.peek() == "_":
                self.next()
                sub_nodes = self.parse_group_nodes()
            gc = m_el("groupChr")
            gcPr = m_el("groupChrPr")
            gcPr.append(m_el("chr", val="⏟"))
            gcPr.append(m_el("pos", val="bot"))
            gcPr.append(m_el("vertJc", val="top"))
            gc.append(gcPr)
            gc.append(self.wrap_e("e", base))
            if sub_nodes:
                lim = m_el("limLow")
                lim.append(self.wrap_e("e", [gc]))
                lim.append(self.wrap_e("lim", sub_nodes))
                return lim
            return gc

        if t == r"\sum":
            sub_nodes = []
            sup_nodes = []
            while self.peek() in ("_", "^"):
                op = self.next()
                if op == "_":
                    sub_nodes = self.parse_group_nodes()
                else:
                    sup_nodes = self.parse_group_nodes()
            # In OMML, nary wraps the summand <m:e>; if limits only, attach next term or thin space
            nary = m_el("nary")
            naryPr = m_el("naryPr")
            naryPr.append(m_el("chr", val="∑"))
            naryPr.append(m_el("limLoc", val="undOvr"))
            if not sub_nodes:
                naryPr.append(m_el("subHide", val="1"))
            if not sup_nodes:
                naryPr.append(m_el("supHide", val="1"))
            nary.append(naryPr)
            nary.append(self.wrap_e("sub", sub_nodes))
            nary.append(self.wrap_e("sup", sup_nodes))
            body_atom = self.parse_item()
            nary.append(self.wrap_e("e", [body_atom] if body_atom is not None else [make_run(" ", normal=True, font_size_half_pt=self.size_hp)]))
            return nary

        if t in SYMBOLS:
            val = SYMBOLS[t]
            is_norm = t in (r"\qquad", r"\quad", r"\,", r"\ ", r"\;", r"\{", r"\}", r"\_")
            return make_run(val, normal=is_norm, font_size_half_pt=self.size_hp)

        if t.startswith("\\"):
            return make_run(t.lstrip("\\"), normal=True, font_size_half_pt=self.size_hp)

        # Digits, punctuation, operators -> upright in standard math, single/multi letters -> math italic
        is_norm = t.isdigit() or (t in "()[]+-=,;:/<>|0123456789.")
        return make_run(t, normal=is_norm, font_size_half_pt=self.size_hp)

    def parse_item(self):
        base = self.parse_atom()
        if base is None:
            return None
        sub_nodes = None
        sup_nodes = None
        while self.peek() in ("_", "^"):
            op = self.next()
            if op == "_":
                sub_nodes = self.parse_group_nodes()
            else:
                sup_nodes = self.parse_group_nodes()
        if sub_nodes is not None and sup_nodes is not None:
            s = m_el("sSubSup")
            s.append(self.wrap_e("e", [base]))
            s.append(self.wrap_e("sub", sub_nodes))
            s.append(self.wrap_e("sup", sup_nodes))
            return s
        if sub_nodes is not None:
            s = m_el("sSub")
            s.append(self.wrap_e("e", [base]))
            s.append(self.wrap_e("sub", sub_nodes))
            return s
        if sup_nodes is not None:
            s = m_el("sSup")
            s.append(self.wrap_e("e", [base]))
            s.append(self.wrap_e("sup", sup_nodes))
            return s
        return base

    def parse_expr(self, stop_at=None):
        nodes = []
        while self.peek() is not None and self.peek() != stop_at:
            item = self.parse_item()
            if item is not None:
                nodes.append(item)
        return nodes


def latex_to_omath(latex_str, font_size_pt=12.0):
    """Convert a LaTeX math string into an lxml <m:oMath> element."""
    cleaned = re.sub(r"\\tag\{[^}]*\}", "", latex_str).strip()
    pre, pool = preprocess_text_commands(cleaned)
    toks = tokenize(pre)
    hp = int(round(font_size_pt * 2))
    parser = Parser(toks, pool, size_hp=hp)
    nodes = parser.parse_expr()

    omath = m_el("oMath")
    if not nodes:
        omath.append(make_run("", normal=True, font_size_half_pt=hp))
    else:
        for nd in nodes:
            omath.append(nd)
    return omath
