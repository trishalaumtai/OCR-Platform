"""Word (.docx) with python-docx: an editable, report-like document.

Layout: A4 portrait, 0.75" margins, page numbers ("Page X of Y", in the export's language) in the
footer. All sizes, spacing and colours live on real Word styles (Normal, Title, Heading 1-3,
Caption, List Bullet and a few named styles of our own: "Table Text", "Generated description",
"Page note", "Formula source", "Source code"), so the user can restyle the whole document from
Word's style gallery. Presets (``style``: professional / minimal / original, see ``style.py``)
change presentation only, never values.

Structure (for screen readers and Word's navigation pane; no accessibility conformance is
claimed): Title -> "Title" style with outline level 1; Section-header -> "Heading 2" when the
document has a Title, else "Heading 1" (heading levels never skip); captions -> "Caption"; list
items -> "List Bullet"; OCR page header/footer/footnote -> small muted "Page note" text with a
label (an exact repeat of an earlier header/footer is skipped: nothing is lost); other text ->
paragraphs (line breaks kept). Key information, when extracted, comes first under "Heading 1".

Reading order is kept and the text flows: OCR pages are NOT forced onto new Word pages (that
wasted most of every page). The OCR page headers/footers that are kept mark where pages changed;
no extra page marker is added, to keep the report clean.

Tables are real Word tables: header rows (``ParsedTable.header_rows``) repeat on each page and are
filled navy with white bold text (professional) or bold with a rule (minimal / original); thin
light borders, compact padding, subtle row banding (professional), rows never split across pages,
numbers right-aligned, total rows (Total / Subtotal / Grand total / Jumlah) bold with a top rule,
merged cells kept, fixed column widths that fit the page (text columns wider than numeric ones).
A wide table (7+ columns, or 5+ columns of long content) goes in a landscape section; the
document returns to portrait when other content follows. A table that cannot be read as a grid
is shown as its source in a monospace paragraph after a short note.

Pictures keep their aspect ratio, fit the text width (and at most ~60% of the text height, so a
picture never leaves a big gap), are never enlarged beyond their size at 96 dpi, and are
down-sampled to about 220 dpi at their printed size when much larger (smaller file). The caption
of a picture is placed right under it (keep-with-next), then the generated description, labelled
"(generated)", which is also the alt text.

Formulas become editable Word equations (OMML), converted from the MathML that ``mathml.py``
produces and sanitises (latex2mathml). The converter knows a fixed set of MathML elements; when a
formula uses anything else, or conversion fails, the readable Unicode form (Cambria Math,
centred) is written instead. In both cases the exact LaTeX source follows in a small muted
"Formula source" paragraph, so a formula can always be checked against (or rebuilt from) its
source and is never silently changed.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Inches, Mm, Pt, RGBColor

from . import style as ds
from .common import (
    Labels,
    ParsedTable,
    clean_text,
    element_text,
    formula_to_readable,
    load_crop,
    parse_latex_table,
    raw_type,
)

EMU_PER_INCH = 914400
GENERATED_STYLE = "Generated description"
TABLE_STYLE = "Table Text"
NOTE_STYLE = "Page note"
FORMULA_SOURCE_STYLE = "Formula source"
CODE_STYLE = "Source code"

PICTURE_DPI = 96  # a crop is never shown larger than its pixel size at this resolution
EMBED_DPI = 220  # crops much sharper than this at their printed size are down-sampled
PICTURE_MAX_HEIGHT = 0.6  # of the text height


def _rgb(hex_colour: str) -> RGBColor:
    return RGBColor.from_string(hex_colour)


# ── Runs and paragraphs ────────────────────────────────────────────────────


def _set_fonts(rpr, font: str) -> None:
    """Sets ascii/hAnsi/cs fonts and drops theme fonts (which would otherwise win)."""
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme"):
        fonts.attrib.pop(qn(attr), None)
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        fonts.set(qn(attr), font)


def _add_lines(paragraph, text: str, *, bold=False, italic=False, size=None, color=None, font=None):
    for i, line in enumerate(clean_text(text).split("\n")):
        run = paragraph.add_run()
        if i > 0:
            run.add_break()  # the line break comes before this line's text
        run.add_text(line)
        if bold:
            run.bold = True
        if italic:
            run.italic = True
        if size:
            run.font.size = size
        if color is not None:
            run.font.color.rgb = color
        if font:
            _set_fonts(run._r.get_or_add_rPr(), font)
    return paragraph


def _outline_level(paragraph, level: int) -> None:
    """Makes a paragraph a heading of ``level`` (0 = top) for navigation and screen readers."""
    outline = OxmlElement("w:outlineLvl")
    outline.set(qn("w:val"), str(level))
    paragraph._p.get_or_add_pPr().append(outline)


# ── Page and styles ─────────────────────────────────────────────────────────


def _setup_section(section) -> None:
    section.orientation = WD_ORIENT.PORTRAIT
    section.page_width, section.page_height = Mm(210), Mm(297)
    margin = Inches(ds.MARGIN_IN)
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = margin
    section.header_distance = section.footer_distance = Inches(0.4)


def _style(doc, name: str, *, base="Normal", kind=WD_STYLE_TYPE.PARAGRAPH):
    try:
        return doc.styles[name]
    except KeyError:
        created = doc.styles.add_style(name, kind)
        created.base_style = doc.styles[base]
        created.quick_style = True
        return created


def _format(style, *, size=None, bold=None, italic=None, color=None, font=None, before=None, after=None,
            line=None, keep_next=None, align=None, indent=None) -> None:
    if font:
        _set_fonts(style.element.get_or_add_rPr(), font)
    if size is not None:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if italic is not None:
        style.font.italic = italic
    if color is not None:
        style.font.color.rgb = _rgb(color)
    pf = style.paragraph_format
    if before is not None:
        pf.space_before = Pt(before)
    if after is not None:
        pf.space_after = Pt(after)
    if line is not None:
        pf.line_spacing = line
    if keep_next is not None:
        pf.keep_with_next = keep_next
    if align is not None:
        pf.alignment = align
    if indent is not None:
        pf.left_indent = Inches(indent)


def _setup_styles(doc, th: ds.Theme) -> None:
    styles = doc.styles
    _format(styles["Normal"], font=ds.FONT, size=ds.SIZE_BODY, color=th.text, before=0, after=5,
            line=ds.LINE_SPACING)
    title = styles["Title"]
    _format(title, font=ds.FONT, size=ds.SIZE_TITLE, bold=True, color=th.heading, before=0, after=10, line=1.0,
            keep_next=True)
    ppr = title.element.get_or_add_pPr()
    for border in ppr.findall(qn("w:pBdr")):
        ppr.remove(border)
    rpr = title.element.get_or_add_rPr()
    for el in rpr.findall(qn("w:spacing")) + rpr.findall(qn("w:kern")):
        rpr.remove(el)
    if th.name == "professional":  # a thin accent rule under the title
        bdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "4"), ("w:color", th.accent)):
            bottom.set(qn(k), v)
        bdr.append(bottom)
        ppr.insert_element_before(
            bdr, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
            "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
            "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
            "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId",
            "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")
    _format(styles["Heading 1"], font=ds.FONT, size=ds.SIZE_H1, bold=True, color=th.heading, before=14, after=4,
            line=1.0)
    _format(styles["Heading 2"], font=ds.FONT, size=ds.SIZE_H2, bold=True, color=th.heading, before=10, after=3,
            line=1.0)
    _format(styles["Heading 3"], font=ds.FONT, size=ds.SIZE_H3, bold=True, color=th.heading, before=8, after=2,
            line=1.0)
    caption = styles["Caption"]
    _format(caption, size=ds.SIZE_CAPTION, bold=False, italic=True, color=th.muted, before=3, after=8, line=1.0)
    for flag in caption.element.findall(qn("w:semiHidden")):
        caption.element.remove(flag)  # show "Caption" in the style gallery
    _format(styles["List Bullet"], after=2)
    _format(_style(doc, TABLE_STYLE), size=ds.SIZE_TABLE, before=0, after=0, line=1.0)
    _format(_style(doc, GENERATED_STYLE), size=ds.SIZE_CAPTION, italic=True, color=th.muted, after=6, indent=0.3)
    _format(_style(doc, NOTE_STYLE), size=ds.SIZE_META, color=th.muted, after=4, line=1.0)
    _format(_style(doc, FORMULA_SOURCE_STYLE), font=ds.MONO_FONT, size=ds.SIZE_META, color=th.muted, before=0,
            after=8, line=1.0, align=WD_ALIGN_PARAGRAPH.CENTER)
    _format(_style(doc, CODE_STYLE), font=ds.MONO_FONT, size=9, after=6, line=1.0)
    for name in ("Footer",):
        try:
            _format(styles[name], size=ds.SIZE_META, color=th.muted, after=0, line=1.0)
        except KeyError:  # pragma: no cover - present in python-docx's template
            pass


def _field(paragraph, instruction: str, placeholder: str) -> None:
    simple = OxmlElement("w:fldSimple")
    simple.set(qn("w:instr"), f" {instruction} ")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = placeholder
    run.append(text)
    simple.append(run)
    paragraph._p.append(simple)


def _page_numbers(section, t: Labels) -> None:
    """"Page X of Y" (in the export's language) centred in the footer, as Word fields."""
    paragraph = section.footer.paragraphs[0]
    paragraph.style = "Footer"
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    template = t("page_of", n="\x00", total="\x01")
    for piece in re.split(r"([\x00\x01])", template):
        if piece == "\x00":
            _field(paragraph, "PAGE", "1")
        elif piece == "\x01":
            _field(paragraph, "NUMPAGES", "1")
        elif piece:
            paragraph.add_run(piece)


# ── Tables ──────────────────────────────────────────────────────────────────

_CURRENCY = r"(?:RM|MYR|USD|SGD|US\$|S\$|\$|£|€|¥)"
_NUMBER = re.compile(
    rf"^{_CURRENCY}?\s?[(\-−+]?\s?{_CURRENCY}?\s?(?:\d{{1,3}}(?:,\d{{3}})+|\d+)?(?:\.\d+)?\)?\s?%?$"
)
_DASH = {"-", "–", "—", "nil", "n/a"}
_TOTAL = re.compile(r"^\s*(?:grand\s+total|sub[\s-]?total|total|jumlah(?:\s+besar|\s+kecil)?)\b", re.IGNORECASE)
CHAR_IN = 0.075  # rough width of one character of table text, in inches


def is_number(text: str) -> bool:
    """Reads as an amount: "1,254.50", "(742.10)", "40.8%", "-45.00", "RM 12.00". Identifiers with
    leading zeros ("0012345") and very long digit strings (account numbers) are not numbers."""
    s = text.strip()
    if not s or not any(ch.isdigit() for ch in s) or not _NUMBER.match(s):
        return False
    if s.count("(") != s.count(")"):
        return False
    digits = re.sub(r"\D", "", s)
    if re.fullmatch(r"0\d+", s) or ("," not in s and "." not in s and len(digits) > 12):
        return False
    return True


def _longest_line(text: str) -> int:
    return max((len(line) for line in clean_text(text).split("\n")), default=0)


def _longest_word(text: str) -> int:
    return max((len(word) for word in clean_text(text).split()), default=0)


class _Grid:
    """What the layout needs to know about a table's cells."""

    def __init__(self, rows: list[list[str]], merges, head: int):
        self.rows = rows
        self.merges = list(merges)
        self.head = head
        self.width = len(rows[0]) if rows else 0
        self.covered = ParsedTable(rows, self.merges).covered()
        self.numeric = self._numeric_columns()

    def spans_columns(self, r: int, c: int) -> bool:
        merge = self.covered.get((r, c))
        return bool(merge) and merge[3] > merge[1]

    def _numeric_columns(self) -> list[bool]:
        out = []
        for c in range(self.width):
            values = [row[c].strip() for r, row in enumerate(self.rows)
                      if r >= self.head and row[c].strip() and self.covered.get((r, c), 1) is not None
                      and not self.spans_columns(r, c) and row[c].strip().lower() not in _DASH]
            out.append(bool(values) and sum(map(is_number, values)) / len(values) >= 0.6)
        return out

    def column_chars(self, cap: int = 45) -> list[int]:
        """A width measure for each column, in characters (body lines, longest header word)."""
        out = []
        for c in range(self.width):
            size = 3
            for r, row in enumerate(self.rows):
                if self.covered.get((r, c), 1) is None or self.spans_columns(r, c):
                    continue
                size = max(size, _longest_word(row[c]) if r < self.head else _longest_line(row[c]))
            out.append(min(size, cap))
        return out

    def is_wide(self) -> bool:
        return self.width >= 7 or (self.width >= 5 and sum(self.column_chars(25)) > 100)

    def column_widths(self, total_in: float) -> list[float]:
        chars = self.column_chars()
        weights = [max(4, n) * (0.85 if num else 1.0) for n, num in zip(chars, self.numeric)]
        widths = [total_in * w / sum(weights) for w in weights]
        floor = min(0.5, total_in / max(1, self.width))
        # Raise narrow columns to the floor, taking the space from the wider ones.
        short = [i for i, w in enumerate(widths) if w < floor]
        if short:
            spare = total_in - floor * len(short)
            rest = [i for i in range(self.width) if i not in short]
            rest_sum = sum(widths[i] for i in rest) or 1
            for i in range(self.width):
                widths[i] = floor if i in short else widths[i] * spare / rest_sum
        return widths

    def is_total(self, r: int) -> bool:
        if r < self.head:
            return False
        first = next((cell for cell in self.rows[r] if cell.strip()), "")
        return bool(_TOTAL.match(first))


def _border(tag: str, size: int, color: str):
    el = OxmlElement(tag)
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(size))
    el.set(qn("w:space"), "0")
    el.set(qn("w:color"), color)
    return el


def _twips(inches: float) -> int:
    return int(round(inches * 1440))


def _table_properties(table, widths_in: list[float], th: ds.Theme) -> None:
    tbl_pr = table._tbl.tblPr
    for child in list(tbl_pr):
        tbl_pr.remove(child)
    width = OxmlElement("w:tblW")
    width.set(qn("w:w"), str(sum(_twips(w) for w in widths_in)))
    width.set(qn("w:type"), "dxa")
    borders = OxmlElement("w:tblBorders")
    for tag in ("w:top", "w:left", "w:bottom", "w:right", "w:insideH", "w:insideV"):
        borders.append(_border(tag, 4, th.border))
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    margins = OxmlElement("w:tblCellMar")
    for tag, value in (("w:top", 29), ("w:left", 86), ("w:bottom", 29), ("w:right", 86)):
        m = OxmlElement(tag)
        m.set(qn("w:w"), str(value))
        m.set(qn("w:type"), "dxa")
        margins.append(m)
    look = OxmlElement("w:tblLook")
    for k, v in (("w:val", "04A0"), ("w:firstRow", "1"), ("w:lastRow", "0"), ("w:firstColumn", "0"),
                 ("w:lastColumn", "0"), ("w:noHBand", "0"), ("w:noVBand", "1")):
        look.set(qn(k), v)
    for child in (width, borders, layout, margins, look):
        tbl_pr.append(child)
    grid = table._tbl.tblGrid
    for col, w in zip(grid.findall(qn("w:gridCol")), widths_in):
        col.set(qn("w:w"), str(_twips(w)))
    for tr in table._tbl.tr_lst:
        for tc, w in zip(tr.tc_lst, widths_in):
            tc.width = Emu(int(w * EMU_PER_INCH))


def _row_flags(tr, *, header: bool) -> None:
    tr_pr = tr.get_or_add_trPr()
    cant = OxmlElement("w:cantSplit")  # a row is never split across pages
    tr_pr.append(cant)
    if header:
        flag = OxmlElement("w:tblHeader")  # repeated at the top of each page
        flag.set(qn("w:val"), "true")
        tr_pr.append(flag)


def _cell_format(tc, *, fill: str | None = None, top: tuple[int, str] | None = None,
                 bottom: tuple[int, str] | None = None) -> None:
    tc_pr = tc.get_or_add_tcPr()
    successors = ("w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark",
                  "w:headers", "w:cellIns", "w:cellDel", "w:cellMerge", "w:tcPrChange")
    if top or bottom:
        borders = OxmlElement("w:tcBorders")
        if top:
            borders.append(_border("w:top", *top))
        if bottom:
            borders.append(_border("w:bottom", *bottom))
        tc_pr.insert_element_before(borders, "w:shd", *successors)
    if fill:
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        tc_pr.insert_element_before(shd, *successors)


def _alignment(grid: _Grid, r: int, c: int, text: str):
    if grid.spans_columns(r, c):
        return WD_ALIGN_PARAGRAPH.CENTER if r < grid.head else WD_ALIGN_PARAGRAPH.LEFT
    if not grid.numeric[c]:
        return WD_ALIGN_PARAGRAPH.LEFT
    if r < grid.head or is_number(text) or text.strip().lower() in _DASH or not text.strip():
        return WD_ALIGN_PARAGRAPH.RIGHT
    return WD_ALIGN_PARAGRAPH.LEFT


# ── Formulas (MathML -> OMML) ───────────────────────────────────────────────


class _Unsupported(Exception):
    pass


_NARY = set("∫∬∭∮∯∰∑∏∐⋃⋂⋁⋀⨁⨂⨀")
_INTEGRALS = set("∫∬∭∮∯∰")
_STOP = {"=", "<", ">", "≤", "≥", "≠", "≈", "≡", "∼", "+", "−", "-", "±", "∓", ",", ";", "→", "⇒", "⇔"}
_OPEN = {"(": ")", "[": "]", "{": "}", "|": "|", "‖": "‖", "⟨": "⟩"}
_ACCENTS = {"^": "̂", "ˆ": "̂", "~": "̃", "˜": "̃", "˙": "̇", "¨": "̈",
            "ˇ": "̌", "´": "́", "`": "̀", "˘": "̆", "→": "⃗", "⃗": "⃗",
            "˚": "̊"}
_BARS = {"¯", "―", "‾", "_", "‐", "-", "−"}
_GROUP = {"⏟": "bot", "⏞": "top"}
_MAX_NODES = 1500


def _local(node) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _text(node) -> str:
    return "".join(node.itertext())


def _m(tag: str, *children, val: str | None = None):
    el = OxmlElement(f"m:{tag}")
    if val is not None:
        el.set(qn("m:val"), val)
    for child in children:
        el.append(child)
    return el


def _arg(tag: str, items: list):
    return _m(tag, *items)


def _run(text: str, style: str | None = None, normal: bool = False):
    run = _m("r")
    if normal or style:
        rpr = _m("rPr")
        rpr.append(_m("nor") if normal else _m("sty", val=style))
        run.append(rpr)
    t = OxmlElement("m:t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    run.append(t)
    return run


def _delimited(open_: str, close: str, parts: list[list], sep: str | None = None):
    props = [_m("begChr", val=open_)]
    if sep is not None:
        props.append(_m("sepChr", val=sep))
    props.append(_m("endChr", val=close))
    return _m("d", _m("dPr", *props), *[_arg("e", p) for p in parts])


def _nary(char: str, sub, sup, body: list):
    props = [_m("chr", val=char), _m("limLoc", val="subSup" if char in _INTEGRALS else "undOvr")]
    if sub is None:
        props.append(_m("subHide", val="1"))
    if sup is None:
        props.append(_m("supHide", val="1"))
    return _m("nary", _m("naryPr", *props), _arg("sub", sub or []), _arg("sup", sup or []), _arg("e", body))


def _nary_parts(node):
    """(char, sub, sup) when ``node`` is a big operator (with or without limits), else None."""
    tag = _local(node)
    kids = list(node)
    if tag == "mo" and _text(node).strip() in _NARY:
        return _text(node).strip(), None, None
    if tag in ("msubsup", "munderover", "msub", "munder", "msup", "mover") and kids:
        base = kids[0]
        if _local(base) != "mo" or _text(base).strip() not in _NARY:
            return None
        char = _text(base).strip()
        if tag in ("msubsup", "munderover") and len(kids) == 3:
            return char, _convert(kids[1]), _convert(kids[2])
        if tag in ("msub", "munder") and len(kids) == 2:
            return char, _convert(kids[1]), None
        if tag in ("msup", "mover") and len(kids) == 2:
            return char, None, _convert(kids[1])
        raise _Unsupported(tag)
    return None


def _sequence(children: list) -> list:
    out: list = []
    i = 0
    while i < len(children):
        node = children[i]
        tag = _local(node)
        # "(" + matrix/binomial + ")" written as separate operators -> one stretchy delimiter.
        if (tag == "mo" and _text(node).strip() in _OPEN and i + 2 < len(children)
                and _local(children[i + 1]) in ("mtable", "mfrac") and _local(children[i + 2]) == "mo"
                and _text(children[i + 2]).strip() == _OPEN[_text(node).strip()]):
            out.append(_delimited(_text(node).strip(), _text(children[i + 2]).strip(), [_convert(children[i + 1])]))
            i += 3
            continue
        nary = _nary_parts(node)
        if nary is not None:
            j = i + 1
            body: list = []
            while j < len(children):
                nxt = children[j]
                if _local(nxt) == "mo" and _text(nxt).strip() in _STOP:
                    break
                if _nary_parts(nxt) is not None:
                    break
                body.append(nxt)
                j += 1
            out.append(_nary(nary[0], nary[1], nary[2], _sequence(body)))
            i = j
            continue
        out.extend(_convert(node))
        i += 1
    return out


def _children(node, count: int) -> list:
    kids = list(node)
    if len(kids) != count:
        raise _Unsupported(_local(node))
    return kids


def _space(width: str) -> list:
    match = re.match(r"\s*(-?[\d.]+)\s*em", width or "")
    em = float(match.group(1)) if match else 0.0
    if em <= 0:
        return []
    return [_run(" " if em >= 0.9 else " " if em >= 0.25 else " ")]


def _convert(node) -> list:
    tag = _local(node)
    kids = list(node)
    if tag in ("math", "mstyle", "mpadded"):
        return _sequence(kids)
    if tag == "mrow":
        first, last = (kids[0], kids[-1]) if kids else (None, None)
        if (first is not None and _local(first) == "mo" and first.get("fence") == "true"
                and first.get("form") == "prefix"):
            closing = ""
            middle = kids[1:]
            if len(kids) > 1 and _local(last) == "mo" and last.get("fence") == "true" and last.get("form") == "postfix":
                closing = _text(last).strip()
                middle = kids[1:-1]
            return [_delimited(_text(first).strip(), closing, [_sequence(middle)])]
        return _sequence(kids)
    if tag == "mi":
        text = _text(node)
        plain = len(text) > 1 or node.get("mathvariant") == "normal"
        return [_run(text, "p" if plain else None)] if text else []
    if tag in ("mn", "mo"):
        text = _text(node)
        return [_run(text, "p")] if text else []
    if tag in ("mtext", "ms"):
        text = _text(node)
        return [_run(text, normal=True)] if text else []
    if tag == "mspace":
        return _space(node.get("width", ""))
    if tag in ("mphantom", "none"):
        return []  # invisible by definition
    if tag in ("msup", "msub", "msubsup", "munder", "mover", "munderover"):
        nary = _nary_parts(node)
        if nary is not None:
            return [_nary(nary[0], nary[1], nary[2], [])]
    if tag == "msup":
        base, sup = _children(node, 2)
        return [_m("sSup", _arg("e", _convert(base)), _arg("sup", _convert(sup)))]
    if tag == "msub":
        base, sub = _children(node, 2)
        return [_m("sSub", _arg("e", _convert(base)), _arg("sub", _convert(sub)))]
    if tag == "msubsup":
        base, sub, sup = _children(node, 3)
        return [_m("sSubSup", _arg("e", _convert(base)), _arg("sub", _convert(sub)), _arg("sup", _convert(sup)))]
    if tag == "mfrac":
        num, den = _children(node, 2)
        parts = [_arg("num", _convert(num)), _arg("den", _convert(den))]
        if (node.get("linethickness") or "").strip() in ("0", "0px", "0em", "0pt"):
            parts.insert(0, _m("fPr", _m("type", val="noBar")))
        return [_m("f", *parts)]
    if tag == "msqrt":
        return [_m("rad", _m("radPr", _m("degHide", val="1")), _m("deg"), _arg("e", _sequence(kids)))]
    if tag == "mroot":
        base, index = _children(node, 2)
        return [_m("rad", _arg("deg", _convert(index)), _arg("e", _convert(base)))]
    if tag == "mover":
        base, over = _children(node, 2)
        mark = _text(over).strip() if _local(over) == "mo" else ""
        if mark in _BARS:
            return [_m("bar", _m("barPr", _m("pos", val="top")), _arg("e", _convert(base)))]
        if mark in _ACCENTS:
            return [_m("acc", _m("accPr", _m("chr", val=_ACCENTS[mark])), _arg("e", _convert(base)))]
        if mark in _GROUP:
            return [_m("groupChr", _m("groupChrPr", _m("chr", val=mark), _m("pos", val="top"), _m("vertJc", val="bot")),
                       _arg("e", _convert(base)))]
        return [_m("limUpp", _arg("e", _convert(base)), _arg("lim", _convert(over)))]
    if tag == "munder":
        base, under = _children(node, 2)
        mark = _text(under).strip() if _local(under) == "mo" else ""
        if mark in _BARS:
            return [_m("bar", _m("barPr", _m("pos", val="bot")), _arg("e", _convert(base)))]
        if mark in _GROUP:
            return [_m("groupChr", _m("groupChrPr", _m("chr", val=mark), _m("pos", val="bot"), _m("vertJc", val="top")),
                       _arg("e", _convert(base)))]
        return [_m("limLow", _arg("e", _convert(base)), _arg("lim", _convert(under)))]
    if tag == "munderover":
        base, under, over = _children(node, 3)
        low = _m("limLow", _arg("e", _convert(base)), _arg("lim", _convert(under)))
        return [_m("limUpp", _arg("e", [low]), _arg("lim", _convert(over)))]
    if tag == "mfenced":
        parts = [_convert(k) for k in kids] or [[]]
        separators = (node.get("separators") or ",").strip()
        return [_delimited(node.get("open", "("), node.get("close", ")"), parts,
                           separators[:1] if len(parts) > 1 else None)]
    if tag == "mtable":
        rows = []
        for tr in kids:
            if _local(tr) != "mtr":
                raise _Unsupported(_local(tr))
            cells = []
            for td in tr:
                if _local(td) != "mtd":
                    raise _Unsupported(_local(td))
                cells.append(_sequence(list(td)))
            rows.append(cells)
        if not rows:
            raise _Unsupported("empty mtable")
        cols = max(len(r) for r in rows)
        if cols == 0:
            raise _Unsupported("empty mtable")
        left = all(td.get("columnalign") == "left" for tr in kids for td in tr)
        mc = _m("mc", _m("mcPr", _m("count", val=str(cols)), _m("mcJc", val="left" if left else "center")))
        matrix = _m("m", _m("mPr", _m("mcs", mc)))
        for cells in rows:
            cells = cells + [[] for _ in range(cols - len(cells))]
            matrix.append(_m("mr", *[_arg("e", c) for c in cells]))
        return [matrix]
    raise _Unsupported(tag)


def latex_to_omml(latex: str):
    """An ``<m:oMathPara>`` for the formula, or None when it cannot be converted faithfully."""
    from .mathml import formula_mathml

    markup = formula_mathml(latex, "")
    if not markup:
        return None
    try:
        root = ET.fromstring(markup)
        if sum(1 for _ in root.iter()) > _MAX_NODES:
            return None
        items = _convert(root)
    except (_Unsupported, ET.ParseError, ValueError, RecursionError):
        return None
    if not items:
        return None
    return _m("oMathPara", _m("oMathParaPr", _m("jc", val="center")), _m("oMath", *items))


# ── The writer ──────────────────────────────────────────────────────────────


def _usable(element: Mapping[str, Any]) -> bool:
    return element.get("type") == "Picture" or bool(element_text(element).strip())


class _Writer:
    def __init__(self, doc, th: ds.Theme, t: Labels):
        self.doc = doc
        self.th = th
        self.t = t
        self.landscape = False
        self.pictures = 0
        self.seen_notes: set[tuple[str, str]] = set()

    # Page geometry of the current (last) section, in inches.
    def text_width(self) -> float:
        s = self.doc.sections[-1]
        return (s.page_width - s.left_margin - s.right_margin) / EMU_PER_INCH

    def text_height(self) -> float:
        s = self.doc.sections[-1]
        return (s.page_height - s.top_margin - s.bottom_margin) / EMU_PER_INCH

    def orient(self, landscape: bool) -> None:
        if landscape == self.landscape:
            return
        body = self.doc.element.body
        if len(body) <= 1:  # nothing written yet: turn the first section instead of adding one
            section = self.doc.sections[-1]
        else:
            section = self.doc.add_section(WD_SECTION.NEW_PAGE)
        width, height = section.page_width, section.page_height
        if landscape != (width > height):
            section.page_width, section.page_height = height, width
        section.orientation = WD_ORIENT.LANDSCAPE if landscape else WD_ORIENT.PORTRAIT
        self.landscape = landscape

    # ── tables
    def table(self, rows: list[list[str]], merges=(), head: int = 1, *, totals=True, first_col_bold=False,
              keep_last_with_next=False) -> None:
        rows = [["" if v is None else str(v) for v in row] for row in rows]
        width = max((len(r) for r in rows), default=0)
        if not width:
            return
        rows = [r + [""] * (width - len(r)) for r in rows]
        grid = _Grid(rows, merges, head)
        th = self.th
        table = self.doc.add_table(rows=len(rows), cols=width)
        widths = grid.column_widths(self.text_width())
        _table_properties(table, widths, th)
        for r0, c0, r1, c1 in grid.merges:
            table.cell(r0, c0).merge(table.cell(r1, c1))
        trs = table._tbl.tr_lst
        style = self.doc.styles[TABLE_STYLE]
        body_index = 0
        totals_at = set()
        for r, tr in enumerate(trs):  # every physical cell (merge continuations too) gets the row's look
            header = r < head
            _row_flags(tr, header=header)
            total = totals and grid.is_total(r)
            if total:
                totals_at.add(r)
            band = bool(not header and not total and th.band_fill and body_index % 2 == 1)
            if not header:
                body_index += 1
            for tc in tr.tc_lst:
                for p in tc.p_lst:  # merge continuations too, so empty cells stay compact
                    p.style = style.style_id
                if header:
                    rule = (8, th.text) if (th.header_fill is None and r == head - 1) else None
                    _cell_format(tc, fill=th.header_fill, bottom=rule)
                elif total:
                    _cell_format(tc, top=(8, th.total_border))
                elif band:
                    _cell_format(tc, fill=th.band_fill)
        cells = table._cells
        for r, row in enumerate(rows):
            header = r < head
            for c, text in enumerate(row):
                if grid.covered.get((r, c), 1) is None:
                    continue
                paragraph = cells[r * width + c].paragraphs[0]
                paragraph.alignment = _alignment(grid, r, c, text)
                if keep_last_with_next and r == len(rows) - 1:
                    paragraph.paragraph_format.keep_with_next = True
                bold = header or r in totals_at or (first_col_bold and c == 0)
                colour = _rgb(th.header_text) if header and th.header_fill else None
                _add_lines(paragraph, text, bold=bold, color=colour)

    def spacer(self) -> None:
        """A small gap after a table (also keeps two tables from merging into one)."""
        paragraph = self.doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.space_before = fmt.space_after = Pt(0)
        fmt.line_spacing = 1.0
        rpr = paragraph._p.get_or_add_pPr()
        mark = OxmlElement("w:rPr")
        size = OxmlElement("w:sz")
        size.set(qn("w:val"), "12")  # a 6 pt paragraph mark
        mark.append(size)
        rpr.append(mark)

    # ── pictures
    def picture(self, element, crops, page_number: int, caption: str | None) -> None:
        self.pictures += 1
        number = self.pictures
        t = self.t
        description = clean_text(element.get("description")).strip()
        text = element_text(element).strip()
        crop = load_crop(crops, element.get("image_url"))
        follow = bool(caption or description or text)
        if crop:
            native_w, native_h = crop.width / PICTURE_DPI, crop.height / PICTURE_DPI
            scale = min(1.0, self.text_width() / native_w, self.text_height() * PICTURE_MAX_HEIGHT / native_h)
            width_in, height_in = native_w * scale, native_h * scale
            data = _embeddable(crops.get(element.get("image_url")), crop, width_in)
            paragraph = self.doc.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fmt = paragraph.paragraph_format
            fmt.space_before, fmt.space_after, fmt.keep_with_next = Pt(4), Pt(2), follow
            fmt.line_spacing = 1.0
            shape = paragraph.add_run().add_picture(io.BytesIO(data), width=Emu(int(width_in * EMU_PER_INCH)),
                                                    height=Emu(int(height_in * EMU_PER_INCH)))
            _set_alt_text(shape, description or t("image_from_page", n=number, p=page_number), t("image_n", n=number))
        else:
            paragraph = self.doc.add_paragraph(style=NOTE_STYLE)
            _add_lines(paragraph, t("image_unavailable", n=number, p=page_number), italic=True)
            paragraph.paragraph_format.keep_with_next = follow
        if caption:
            paragraph = _add_lines(self.doc.add_paragraph(style="Caption"), caption)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.keep_with_next = bool(description or text)
        if description:
            paragraph = self.doc.add_paragraph(style=GENERATED_STYLE)
            _add_lines(paragraph, t("image_description") + ": ", bold=True)
            _add_lines(paragraph, description, italic=True)
            paragraph.paragraph_format.keep_with_next = bool(text)
        if text:
            paragraph = self.doc.add_paragraph()
            _add_lines(paragraph, t("text_in_image") + ": ", bold=True)
            _add_lines(paragraph, text)

    # ── formulas
    def formula(self, latex: str) -> None:
        omml = latex_to_omml(latex)
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt = paragraph.paragraph_format
        fmt.space_before, fmt.space_after, fmt.keep_with_next = Pt(4), Pt(1), True
        if omml is not None:
            paragraph._p.append(omml)
        else:
            _add_lines(paragraph, formula_to_readable(latex), font=ds.MATH_FONT)
        source = self.doc.add_paragraph(style=FORMULA_SOURCE_STYLE)
        _add_lines(source, f"{self.t('latex_source')}: {clean_text(latex).strip()}")

    # ── the document
    def body(self, result: Mapping[str, Any], crops: Mapping[str, bytes]) -> None:
        items = [((p.get("page_number") or 0) + 1, e)
                 for p in result.get("pages") or [] for e in p.get("elements") or [] if _usable(e)]
        kinds = [e.get("type") for _, e in items]
        has_title = any(k == "Title" for k in kinds)
        section_style = "Heading 2" if has_title else "Heading 1"
        parsed: dict[int, ParsedTable | None] = {
            i: parse_latex_table(element_text(e)) for i, (_, e) in enumerate(items) if kinds[i] == "Table"
        }
        wide = {i: bool(p) and _Grid(p.rows, p.merges, p.header_rows()).is_wide() for i, p in parsed.items()}

        def owner(i: int) -> int | None:
            """The picture or table a caption belongs to (under a picture, above a table)."""
            prev = kinds[i - 1] if i > 0 else None
            nxt = kinds[i + 1] if i + 1 < len(items) else None
            if prev == "Picture":
                return i - 1
            if nxt == "Table":
                return i + 1
            if nxt == "Picture":
                return i + 1
            if prev == "Table":
                return i - 1
            return None

        owners = {i: owner(i) for i, k in enumerate(kinds) if k == "Caption"}
        landscape = []
        for i in range(len(items)):
            target = owners.get(i)
            landscape.append(wide.get(i if target is None else target, False))
        # A heading right before a landscape table goes with it (never alone at the foot of a page).
        for i in range(len(items) - 2, -1, -1):
            if kinds[i] in ("Title", "Section-header") and landscape[i + 1]:
                landscape[i] = True

        i = 0
        while i < len(items):
            page_number, element = items[i]
            kind = kinds[i]
            text = element_text(element).strip()
            self.orient(landscape[i])
            if kind == "Picture":
                caption = None
                if i + 1 < len(items) and kinds[i + 1] == "Caption" and owners.get(i + 1) == i:
                    caption = element_text(items[i + 1][1]).strip()
                self.picture(element, crops, page_number, caption)
                i += 2 if caption is not None else 1
                continue
            if kind == "Title":
                paragraph = self.doc.add_paragraph(style="Title")
                _outline_level(paragraph, 0)
                _add_lines(paragraph, text)
            elif kind == "Section-header":
                _add_lines(self.doc.add_paragraph(style=section_style), text)
            elif kind == "Caption":
                paragraph = _add_lines(self.doc.add_paragraph(style="Caption"), text)
                own = owners.get(i)
                if own is not None and own > i:
                    paragraph.paragraph_format.keep_with_next = True
                    paragraph.paragraph_format.space_after = Pt(3)
            elif kind == "Formula":
                self.formula(text)
            elif kind == "Table":
                table = parsed.get(i)
                caption_after = i + 1 < len(items) and owners.get(i + 1) == i
                if table:
                    self.table(table.rows, table.merges, table.header_rows(), keep_last_with_next=caption_after)
                    if not caption_after:
                        self.spacer()
                else:
                    note = self.doc.add_paragraph(style=NOTE_STYLE)
                    _add_lines(note, self.t("not_grid_note"), italic=True)
                    note.paragraph_format.keep_with_next = True
                    _add_lines(self.doc.add_paragraph(style=CODE_STYLE), text)
            elif raw_type(element) == "list-item":
                _add_lines(self.doc.add_paragraph(style="List Bullet"), text)
            elif raw_type(element) in ("page-header", "page-footer", "footnote"):
                key = (raw_type(element), text)
                if key[0] != "footnote" and key in self.seen_notes:
                    i += 1
                    continue  # the same running header/footer again: shown once
                self.seen_notes.add(key)
                paragraph = self.doc.add_paragraph(style=NOTE_STYLE)
                _add_lines(paragraph, self.t(key[0].replace("-", "_")) + ": ", bold=True)
                _add_lines(paragraph, text)
            else:
                _add_lines(self.doc.add_paragraph(), text)
            i += 1


def _set_alt_text(inline_shape, description: str, name: str) -> None:
    doc_pr = inline_shape._inline.docPr
    doc_pr.set("descr", clean_text(description))
    doc_pr.set("title", clean_text(name))


def _embeddable(raw: bytes | None, crop, width_in: float) -> bytes:
    """The image bytes to embed: down-sampled to ~EMBED_DPI at its printed width when much larger;
    a JPEG crop stays JPEG (smaller than the PNG it would become)."""
    from PIL import Image

    is_jpeg = bool(raw) and raw[:3] == b"\xff\xd8\xff"
    target = int(round(width_in * EMBED_DPI))
    if crop.width <= target * 1.25:
        return raw if is_jpeg else crop.png
    try:
        with Image.open(io.BytesIO(raw if is_jpeg else crop.png)) as image:
            image.load()
            height = max(1, int(round(crop.height * target / crop.width)))
            small = image.resize((target, height), Image.LANCZOS)
            buffer = io.BytesIO()
            if is_jpeg:
                small.convert("RGB").save(buffer, "JPEG", quality=88)
            else:
                small.save(buffer, "PNG")
            return buffer.getvalue()
    except Exception:  # noqa: BLE001 - keep the original when it cannot be resized
        return raw if is_jpeg else crop.png


# ── Key information ─────────────────────────────────────────────────────────


def _add_key_information(writer: _Writer, fields: Mapping[str, Any], t: Labels) -> None:
    from .fields_export import (
        category_label,
        has_line_items,
        key_headers,
        key_rows,
        line_item_headers,
        line_item_rows,
    )

    doc = writer.doc
    _add_lines(doc.add_paragraph(style="Heading 1"), t("key_information"))
    _add_lines(doc.add_paragraph(), f"{t('document_type')}: {category_label(fields, t)}")
    rows = [[r.field, r.value, r.normalised, r.source, r.page, r.evidence] for r in key_rows(fields, t)]
    _simple_table(writer, key_headers(t), rows, row_headers=True)
    if has_line_items(fields):
        _add_lines(doc.add_paragraph(style="Heading 2"), t("line_items"))
        _simple_table(writer, line_item_headers(t), line_item_rows(fields))
    _add_form_sections(writer, fields, t)
    doc.add_page_break()


def _simple_table(writer: _Writer, headers: Sequence[str], rows: Sequence[Sequence[Any]], *,
                  row_headers: bool = False) -> None:
    writer.table([list(headers)] + [list(r) for r in rows], head=1, totals=False, first_col_bold=row_headers)
    writer.spacer()


def _add_form_sections(writer: _Writer, fields: Mapping[str, Any], t: Labels) -> None:
    """"Form fields" and "Checkboxes" under "Heading 2" (each only when present). A box's state is
    written as words ("Ticked" / "Not ticked") beside its glyph, never as a glyph alone."""
    from .fields_export import (
        CHECKED_GLYPH,
        UNCHECKED_GLYPH,
        checkbox_headers,
        checkbox_rows,
        form_headers,
        form_label,
        form_rows,
        has_checkboxes,
        has_form_fields,
        tick_state,
        yes_no,
    )

    doc = writer.doc
    if has_form_fields(fields):
        _add_lines(doc.add_paragraph(style="Heading 2"), form_label(t, "form_fields"))
        rows = [[r.label, r.value, r.page, r.evidence] for r in form_rows(fields)]
        _simple_table(writer, form_headers(t), rows, row_headers=True)
    if has_checkboxes(fields):
        _add_lines(doc.add_paragraph(style="Heading 2"), form_label(t, "checkboxes"))
        rows = [
            [r.group, r.label, f"{CHECKED_GLYPH if r.checked else UNCHECKED_GLYPH} {tick_state(r.checked, t)}", r.page,
             yes_no(r.corrected, t)]
            for r in checkbox_rows(fields)
        ]
        _simple_table(writer, checkbox_headers(t, state=True), rows)
        _add_lines(doc.add_paragraph(style=NOTE_STYLE), form_label(t, "checkbox_note"), italic=True)


# ── Entry point ─────────────────────────────────────────────────────────────


def write_docx(
    job: Mapping[str, Any], result: Mapping[str, Any], crops: Mapping[str, bytes], name: str, out,
    language: str = "en", fields: Mapping[str, Any] | None = None, *, style: str = "professional",
) -> None:
    t = Labels(language)
    th = ds.theme(style)
    doc = Document()
    _setup_section(doc.sections[0])
    _setup_styles(doc, th)
    _page_numbers(doc.sections[0], t)
    props = doc.core_properties
    props.title = clean_text(name)[:255]
    props.author = "OCR Platform"
    props.last_modified_by = "OCR Platform"
    props.comments = ""
    props.language = t.lang  # the language of the labels; the OCR text may be in any language
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    props.created = now
    props.modified = now

    writer = _Writer(doc, th, t)
    if fields is not None:
        _add_key_information(writer, fields, t)
    writer.body(result, crops)
    doc.save(out)
