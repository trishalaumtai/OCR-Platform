"""Excel (.xlsx) with openpyxl.

Workbook
- One worksheet per table, in document order, named "T3 p4 Short title": the table's number (as
  on the review page) and its page first, so sheets with similar headings are told apart, then as
  much of its title as fits. The title is its caption without the "Table 1:" label ("Staff
  directory"), else the Title / Section-header directly before it, else a short paragraph
  directly before it that introduces it (three or more words ending with ":", "The movement in
  advances is as follows:"; never a label line such as "Bill To: ..."); an ALL-CAPS title is put
  in sentence case. Without a title: "T3 p4". A table split across pages: "T3–4 p4–5". Names are
  cleaned for Excel (at most 31 characters, none of ``[]:*?/\\``, unique ignoring case).
- A table the OCR service split across pages becomes one sheet only when the continuation is
  reliable: the parts are on consecutive pages, the earlier part is the last thing on its page and
  the next the first thing on the next page (page headers/footers/footnotes ignored), both have the
  same width and the same header row(s) (text and merges), and the later part has no caption of its
  own (or the same caption, or one saying "continued"/"sambungan"). The repeated header rows are
  dropped; every data row is kept. Unrelated tables are never combined.
- A "Contents" sheet comes first when there are three or more table sheets, or key information:
  document name, page count, document type, then one row per sheet (link to it, table number(s),
  source page(s), rows x columns, caption). A single-table workbook has no Contents sheet.
- Key information (when extracted): "Key information" (Field, Value, Normalised, Source, Page,
  Evidence), "Line items", "Form fields" and "Checkboxes" sheets (each only when present), after
  Contents and before the tables. Values stay text exactly as in the document; the normalised
  column is a number or date cell when unambiguous.
- A table that cannot be read as a grid gets a sheet with a note and its source text; an empty
  table gets none. Labels are English or Malay.

Layout and styling (presets from ``style.py``; presentation only, never values)
- Row 1: the table's title (caption, heading or "Table N"), bold 14 pt in the heading colour.
- Header row(s): bold, vertically centred, wrapped; navy fill with white text in "professional",
  bold black text with a heavier rule in "minimal" and "original" (no fill).
- Data rows: 10 pt; thin borders (not in "original"); alternating white / light grey rows in
  "professional"; numbers right-aligned (a column that is mostly numbers is right-aligned
  throughout), text left-aligned and wrapped. A total row (first non-empty cell starts with Total,
  Subtotal, Grand total or Jumlah) is bold with a rule above.
- Column widths fit the content (at most 50); panes frozen below the header rows; AutoFilter only
  on flat tables (one header row, no merged cells); merged cells merged. Printing: fit to page
  width, header rows repeated on every page, landscape for tables of 7 or more columns, A4.
  Excel's gridlines stay on in every style (on screen only; they are not printed), so the sheet
  looks like an ordinary spreadsheet around the table's own borders.
- Cells share a handful of named styles ("OCR ..."), so large tables stay small and fast.

Values (exact; never formulas, never invented totals)
- A cell becomes a number only when that is unambiguous: "1,234.50" -> 1234.5 shown "#,##0.00",
  "-3", "0.5", "40.8%" -> 0.408 shown "0.0%", and accounting negatives "(742,118.25)" ->
  -742118.25 shown with parentheses (only with decimals or thousands separators, so list labels
  like "(1)" stay text). In a column with accounting negatives the positive numbers get the same
  format, so the digits line up. Thousands separators and decimals are shown as in the source.
- Text: leading zeros ("00123"), long digit runs (10 or more digits without separators: phone,
  account and ID numbers, never shown in scientific notation), more than 15 significant digits,
  anything with letters or a currency symbol ("RM 12.00" stays text exactly as written; a column
  whose header names the currency, "Amount (RM)", holds plain numbers), "-", and header cells.
- Dates: only ISO "YYYY-MM-DD" becomes a date. "01/01/2025" stays text, because day/month order
  cannot be told reliably and Excel would show it in the reader's locale.
- Empty cells stay empty (never 0).
- Formula-injection safe: no cell is ever a formula. Text is stored with the string data type
  (openpyxl would otherwise turn "=..." into a formula) and, when it starts with = + - @ tab or CR,
  with Excel's quote prefix, so editing the cell later does not turn it into one either. A real
  number such as "-45.00" is still a number.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, NamedStyle, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink

from .common import FoundTable, Labels, ParsedTable, clean_text
from .csv_export import TableContext, is_continued_caption, short_title, table_contexts
from .style import FONT, theme

_GROUPED = re.compile(r"^(-)?(\d{1,3}(?:,\d{3})+)(?:\.(\d+))?$")
_PLAIN = re.compile(r"^(-)?(\d+)(?:\.(\d+))?$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_TOTAL = re.compile(r"^(?:grand\s+total|sub-?\s*total|total|jumlah)\b", re.IGNORECASE)
_SHEET_BAD = re.compile(r"[\[\]:*?/\\\x00-\x1f]")
MAX_CELL = 32767  # Excel's limit for one cell's text
MAX_WIDTH = 50
MIN_WIDTH = 6
WIDE_TABLE = 7  # columns from which a table prints landscape
PORTRAIT_CHARS = 100  # column widths (characters) that still print legibly on portrait A4
TITLE_ROWS = 1  # the title row above each table


# ── Values ──────────────────────────────────────────────────────────────────


def _number_format(grouped: bool, decimals: int, percent: bool = False) -> str:
    fmt = "#,##0" if grouped else "0"
    if decimals:
        fmt += "." + "0" * decimals
    return fmt + ("%" if percent else "")


@dataclass(frozen=True)
class _Number:
    value: float | int
    grouped: bool
    decimals: int
    percent: bool
    paren: bool  # written as an accounting negative "(1,234.00)"

    def number_format(self, paren_column: bool = False) -> str:
        core = _number_format(self.grouped, self.decimals, self.percent)
        if self.paren or (paren_column and not self.percent and self.value >= 0):
            return f"{core}_);({core})"
        return core


def _parse(text: str) -> _Number | None:
    s = text.strip()
    paren = len(s) > 2 and s[0] == "(" and s[-1] == ")"
    if paren:
        s = s[1:-1].strip()
    percent = s.endswith("%")
    if percent:
        if paren:
            return None
        s = s[:-1].rstrip()
    match = _GROUPED.match(s)
    grouped = bool(match)
    if not match:
        match = _PLAIN.match(s)
    if not match:
        return None
    sign, integer, fraction = match.group(1), match.group(2).replace(",", ""), match.group(3) or ""
    if paren and (sign or not (grouped or fraction)):
        return None  # "(-5)" is unclear; "(1)" is a list label, not -1
    if len(integer) > 1 and integer.startswith("0"):
        return None  # "00123", "0123": an identifier, not a number
    if not grouped and not fraction and len(integer) >= 10:
        return None  # phone / account / ID numbers
    if len(integer) + len(fraction) > 15:
        return None  # beyond a double's precision: keep exactly as written
    number: float | int = float(f"{integer}.{fraction}") if fraction else int(integer)
    if sign or paren:
        number = -number
    if percent:
        number = number / 100
    return _Number(number, grouped, len(fraction), percent, paren)


def parse_number(text: str) -> tuple[float | int, str] | None:
    """(value, number format) when ``text`` is unambiguously a number, else None."""
    number = _parse(text)
    return None if number is None else (number.value, number.number_format())


def parse_date(text: str) -> date | None:
    match = _ISO_DATE.match(text.strip())
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def set_text(cell, text: str) -> None:  # noqa: ANN001
    """Stores ``text`` as a string cell, never a formula. Set the cell's style before calling this
    (a named style resets the quote prefix)."""
    value = clean_text(text)[:MAX_CELL]
    if not value:
        cell.value = None  # an empty cell, not an empty string
        return
    cell.value = value
    cell.data_type = "s"
    if value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        cell.quotePrefix = True  # Excel's "treat as text" flag


def set_value(cell, text: str) -> None:  # noqa: ANN001
    number = parse_number(text)
    if number is not None:
        cell.value, cell.number_format = number
        return
    day = parse_date(text)
    if day is not None:
        cell.value = day
        cell.number_format = "yyyy-mm-dd"
        return
    set_text(cell, text)


def _text_width(text: str) -> int:
    """Display width of the longest line (East Asian wide characters count double)."""
    best = 0
    for line in text.split("\n"):
        width = sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in line)
        best = max(best, width)
    return best


# ── Styles ──────────────────────────────────────────────────────────────────


class _Styles:
    """The workbook's named styles for one preset, created on first use and shared by every cell."""

    def __init__(self, wb: Workbook, style: str) -> None:
        self.wb = wb
        self.theme = th = theme(style)
        self.bordered = th.name != "original"
        thin = Side(style="thin", color=th.border)
        self._border = Border(left=thin, right=thin, top=thin, bottom=thin) if self.bordered else Border()
        rule = Side(style="thin", color=th.total_border)
        self._total_border = (
            Border(left=thin, right=thin, top=rule, bottom=thin) if self.bordered else Border(top=rule)
        )
        heavy = Side(style="medium", color=th.text)
        if th.header_fill:
            self._header_border = self._border
        elif self.bordered:
            self._header_border = Border(left=thin, right=thin, top=thin, bottom=heavy)
        else:
            self._header_border = Border(bottom=heavy)
        self._band = PatternFill("solid", fgColor=th.band_fill) if th.band_fill else None
        self._made: set[str] = set()
        self.header_right = Alignment(horizontal="right", vertical="center", wrap_text=True)
        self.header_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
        self.text_right = Alignment(horizontal="right", vertical="top", wrap_text=True)
        self.link_font = Font(name=FONT, size=10, color=th.accent, underline="single")

    def _named(self, name: str, **parts: Any) -> str:
        if name not in self._made:
            self.wb.add_named_style(NamedStyle(name=name, **parts))
            self._made.add(name)
        return name

    @property
    def title(self) -> str:
        return self._named("OCR Title", font=Font(name=FONT, size=14, bold=True, color=self.theme.heading),
                           alignment=Alignment(vertical="center"))

    @property
    def label(self) -> str:
        return self._named("OCR Label", font=Font(name=FONT, size=10, bold=True, color=self.theme.text),
                           alignment=Alignment(vertical="top"))

    @property
    def header(self) -> str:
        th = self.theme
        fill = PatternFill("solid", fgColor=th.header_fill) if th.header_fill else PatternFill()
        return self._named("OCR Header", font=Font(name=FONT, size=10, bold=True, color=th.header_text), fill=fill,
                           border=self._header_border,
                           alignment=Alignment(horizontal="left", vertical="center", wrap_text=True))

    def data(self, kind: str, band: bool, total: bool) -> str:
        """kind: "text" (left, wrapped), "text_right" (in a numeric column) or "number"."""
        band = band and self._band is not None
        name = "OCR " + {"text": "Text", "text_right": "Text Right", "number": "Number"}[kind]
        name += " Band" * band + " Total" * total
        if name in self._made:
            return name
        if kind == "number":
            alignment = Alignment(horizontal="right", vertical="top")
        else:
            alignment = Alignment(horizontal="left" if kind == "text" else "right", vertical="top", wrap_text=True)
        return self._named(
            name,
            font=Font(name=FONT, size=10, bold=total, color=self.theme.text),
            fill=self._band if band else PatternFill(),
            border=self._total_border if total else self._border,
            alignment=alignment,
        )


# ── Sheet names ─────────────────────────────────────────────────────────────


def _clean_sheet_name(text: str) -> str:
    name = re.sub(r"\s+", " ", _SHEET_BAD.sub(" ", clean_text(text))).strip().strip("'").strip()
    if len(name) > 31:
        cut = name[:31]
        space = cut.rfind(" ")
        name = (cut[:space] if space >= 15 else cut).rstrip(" -–—,.;(")
    if name.lower() == "history":  # reserved by Excel
        name += " 1"
    return name


def _unique(base: str, used: set[str]) -> str:
    name, n = base, 2
    while name.lower() in used:
        suffix = f" ({n})"
        name = base[: 31 - len(suffix)].rstrip() + suffix
        n += 1
    used.add(name.lower())
    return name


def _readable_title(title: str) -> str:
    """An ALL-CAPS heading in sentence case, so more of it fits: "STATEMENTS OF CASH FLOWS" ->
    "Statements of cash flows". Mixed case is kept as written."""
    letters = [ch for ch in title if ch.isalpha()]
    if len(letters) >= 4 and all(ch.isupper() for ch in letters):
        lower = title.lower()
        return lower[:1].upper() + lower[1:]
    return title


def sheet_prefix(numbers: list[int], pages: list[int]) -> str:
    """"T3 p4" (table 3 on page 4); a table split across pages: "T3–4 p4–5"."""

    def span(values: list[int]) -> str:
        return str(values[0]) if values[0] == values[-1] else f"{values[0]}–{values[-1]}"

    return f"T{span(numbers)} p{span(pages)}"


def sheet_names(tables: list[FoundTable], t: Labels | None = None, reserved: tuple[str, ...] = (),
                titles: list[str | None] | None = None, prefixes: list[str] | None = None) -> list[str]:
    """Unique sheet names (Excel ignores case) of at most 31 characters: "T3 p4 Short title" (the
    table's number and page, then as much of its title as fits), or "T3 p4" without a title. The
    number and page come first, so sheets with similar headings are still told apart."""
    used = {r.lower() for r in reserved}
    names = []
    for index, table in enumerate(tables):
        title = titles[index] if titles and index < len(titles) else None
        prefix = prefixes[index] if prefixes and index < len(prefixes) else sheet_prefix([table.number], [table.page])
        base = _clean_sheet_name(f"{prefix} {_readable_title(title)}") if title else ""
        names.append(_unique(base or _clean_sheet_name(prefix), used))
    return names


def _sheet_ref(name: str) -> str:
    return "'" + name.replace("'", "''") + "'!A1"


# ── Tables split across pages ───────────────────────────────────────────────


@dataclass
class _TableSheet:
    parts: list[FoundTable]
    parsed: ParsedTable | None
    title: str  # the title row
    name: str | None  # the sheet name candidate (None -> "Table N")

    @property
    def first(self) -> FoundTable:
        return self.parts[0]

    def span(self, values: list[int]) -> str | int:
        return values[0] if values[0] == values[-1] else f"{values[0]}–{values[-1]}"


def _norm(row: list[str]) -> list[str]:
    return [re.sub(r"\s+", " ", c).strip().casefold() for c in row]


def _continues(first: FoundTable, prev: FoundTable, prev_ctx: TableContext, nxt: FoundTable,
               nxt_ctx: TableContext) -> bool:
    a, b, head_of = prev.parsed, nxt.parsed, first.parsed
    if not a or not b or not head_of:
        return False
    if nxt.page != prev.page + 1 or not prev_ctx.last_on_page or not nxt_ctx.first_on_page:
        return False
    if a.width != b.width or head_of.width != b.width:
        return False
    head = head_of.header_rows()
    if b.header_rows() != head or len(b.rows) <= head:
        return False
    header = _norm(sum(head_of.rows[:head], []))
    if not any(re.search(r"[^\W\d_]", c) for c in header):
        return False  # no real header text to recognise the table by
    if header != _norm(sum(b.rows[:head], [])):
        return False
    if {m for m in head_of.merges if m[0] < head} != {m for m in b.merges if m[0] < head}:
        return False
    if any(m[0] < head <= m[2] for m in b.merges):
        return False
    return nxt.caption is None or nxt.caption == first.caption or is_continued_caption(nxt.caption)


def _combine(parts: list[FoundTable]) -> ParsedTable:
    first = parts[0].parsed
    head = first.header_rows()
    rows = [list(r) for r in first.rows]
    merges = list(first.merges)
    for part in parts[1:]:
        offset = len(rows) - head
        rows += [list(r) for r in part.parsed.rows[head:]]
        merges += [(r0 + offset, c0, r1 + offset, c1) for r0, c0, r1, c1 in part.parsed.merges if r0 >= head]
    return ParsedTable(rows=rows, merges=merges)


def table_sheets(tables: list[FoundTable], result: Mapping[str, Any], t: Labels) -> list[_TableSheet]:
    """The table sheets in document order, with reliable page continuations combined."""
    contexts = table_contexts(result)

    def ctx(table: FoundTable) -> TableContext:
        index = table.number - 1
        return contexts[index] if 0 <= index < len(contexts) else TableContext(None, False, False)

    groups: list[list[FoundTable]] = []
    for table in tables:
        if groups and _continues(groups[-1][0], groups[-1][-1], ctx(groups[-1][-1]), table, ctx(table)):
            groups[-1].append(table)
        else:
            groups.append([table])
    sheets = []
    for parts in groups:
        first = parts[0]
        name = short_title(first, ctx(first))
        parsed = _combine(parts) if len(parts) > 1 else first.parsed
        sheets.append(_TableSheet(parts, parsed, first.caption or name or t("table_n", n=first.number), name))
    return sheets


# ── Writing ─────────────────────────────────────────────────────────────────


def _write_not_grid(ws, table: FoundTable, t: Labels, st: _Styles) -> None:  # noqa: ANN001
    note = ws.cell(1, 1)
    note.style = st.label
    set_text(note, t("not_grid_note"))
    source = ws.cell(2, 1)
    set_text(source, table.latex)
    source.alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 100


def _write_grid(ws, parsed: ParsedTable, title: str, st: _Styles) -> None:  # noqa: ANN001
    rows, width = parsed.rows, parsed.width
    head = parsed.header_rows()
    covered = parsed.covered()
    top = TITLE_ROWS + 1  # sheet row of the first header row

    title_cell = ws.cell(1, 1)
    title_cell.style = st.title
    set_text(title_cell, title)
    ws.row_dimensions[1].height = 22

    # First pass: what each data cell is, and which columns are numeric.
    numbers: dict[tuple[int, int], _Number] = {}
    dates: dict[tuple[int, int], date] = {}
    filled, numeric_count, paren_cols = [0] * width, [0] * width, set()
    widths = [0] * width
    for r in range(len(rows)):
        for c, text in enumerate(rows[r]):
            anchor = covered.get((r, c), False)
            if anchor is None:
                continue
            spans = bool(anchor) and anchor[3] > anchor[1]
            s = text.strip()
            if not s:
                continue
            if r < head:
                if not spans:
                    longest = max((_text_width(w) for w in s.split()), default=0)
                    full = _text_width(s)
                    widths[c] = max(widths[c], full if full <= 20 else max(longest, 20))
                continue
            if not spans:
                widths[c] = max(widths[c], _text_width(s))
            filled[c] += 1
            number = _parse(s)
            if number is not None:
                numbers[(r, c)] = number
                numeric_count[c] += 1
                if number.paren:
                    paren_cols.add(c)
            else:
                day = parse_date(s)
                if day is not None:
                    dates[(r, c)] = day
    numeric = [bool(numeric_count[c]) and numeric_count[c] * 2 >= filled[c] for c in range(width)]

    for r in range(head):
        for c, text in enumerate(rows[r]):
            anchor = covered.get((r, c), False)
            if anchor is None:
                continue
            cell = ws.cell(top + r, c + 1)
            cell.style = st.header
            if anchor and anchor[3] > anchor[1]:
                cell.alignment = st.header_center
            elif numeric[c]:
                cell.alignment = st.header_right
            set_text(cell, text)

    for r in range(head, len(rows)):
        row = rows[r]
        band = (r - head) % 2 == 1
        first = next((x.strip() for x in row if x.strip()), "")
        total = bool(_TOTAL.match(first))
        for c, text in enumerate(row):
            if covered.get((r, c), False) is None:
                continue
            cell = ws.cell(top + r, c + 1)
            number = numbers.get((r, c))
            if number is not None:
                cell.style = st.data("number", band, total)
                cell.value = number.value
                cell.number_format = number.number_format(c in paren_cols)
            elif (r, c) in dates:
                cell.style = st.data("number", band, total)
                cell.value = dates[(r, c)]
                cell.number_format = "yyyy-mm-dd"
            else:
                cell.style = st.data("text_right" if numeric[c] else "text", band, total)
                set_text(cell, text)

    for r0, c0, r1, c1 in parsed.merges:
        ws.merge_cells(start_row=top + r0, start_column=c0 + 1, end_row=top + r1, end_column=c1 + 1)

    for c in range(width):
        ws.column_dimensions[get_column_letter(c + 1)].width = max(MIN_WIDTH, min(MAX_WIDTH, widths[c] + 3))
    last_header = top + head - 1
    if head:
        ws.freeze_panes = ws.cell(last_header + 1, 1)
        ws.print_title_rows = f"{top}:{last_header}"
    if head == 1 and not parsed.merges and len(rows) > head:
        ws.auto_filter.ref = f"A{top}:{get_column_letter(width)}{top + len(rows) - 1}"
    ws.page_setup.orientation = "landscape" if width >= WIDE_TABLE else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _print_setup(ws) -> None:  # noqa: ANN001
    """A4, one page wide, for a sheet that has no print setup of its own yet (the Contents and
    key-information sheets; table sheets set theirs in _write_grid). A sheet whose header is
    row 1 (frozen at A2) repeats that row on every printed page."""
    if ws.page_setup.paperSize is not None:
        return
    # Landscape when it has many columns or is wide in characters (the key-information sheets'
    # Evidence column): portrait would shrink the text too far to fit one page wide.
    total = sum(ws.column_dimensions[get_column_letter(c)].width or 8.43 for c in range(1, ws.max_column + 1))
    wide = ws.max_column >= WIDE_TABLE or total > PORTRAIT_CHARS
    ws.page_setup.orientation = "landscape" if wide else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    if ws.freeze_panes == "A2":
        ws.print_title_rows = "1:1"


def _header(ws, headers: list[str], widths: tuple[int, ...], st: _Styles) -> None:  # noqa: ANN001
    for c, label in enumerate(headers, start=1):
        cell = ws.cell(1, c)
        cell.style = st.header
        set_text(cell, label)
    for c, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = width
    ws.freeze_panes = "A2"


def _normalised(cell, text: str, kind: str) -> None:  # noqa: ANN001
    if kind in ("amount", "percentage") and parse_number(text) is not None:
        cell.value, cell.number_format = parse_number(text)
    elif kind == "date" and parse_date(text) is not None:
        cell.value, cell.number_format = parse_date(text), "yyyy-mm-dd"
    else:
        set_text(cell, text)


def _write_fields(wb, fields: Mapping[str, Any], t: Labels, st: _Styles) -> tuple[str, ...]:  # noqa: ANN001
    """The Key information (and Line items, Form fields, Checkboxes) sheets. Returns their names."""
    from .fields_export import has_line_items, key_headers, key_rows, line_item_headers, line_item_rows

    ws = wb.create_sheet(t("key_information")[:31])
    _header(ws, key_headers(t), (28, 36, 16, 30, 8, 60), st)
    for r, row in enumerate(key_rows(fields, t), start=2):
        set_text(ws.cell(r, 1), row.field)
        set_text(ws.cell(r, 2), row.value)
        _normalised(ws.cell(r, 3), row.normalised, row.kind)
        set_text(ws.cell(r, 4), row.source)
        if row.page is not None:
            ws.cell(r, 5).value = row.page
        set_text(ws.cell(r, 6), row.evidence)
    names = [ws.title]
    if has_line_items(fields):
        items = wb.create_sheet(t("line_items")[:31])
        _header(items, line_item_headers(t), (40, 12, 14, 14, 8, 8), st)
        for r, row in enumerate(line_item_rows(fields), start=2):
            set_text(items.cell(r, 1), row[0])
            for c in (1, 2, 3):
                if row[c]:
                    set_value(items.cell(r, c + 1), row[c])
            for c in (4, 5):
                if row[c] is not None:
                    items.cell(r, c + 1).value = row[c]
        names.append(items.title)
    names += _write_forms(wb, fields, t, st)
    return tuple(names)


def _write_forms(wb, fields: Mapping[str, Any], t: Labels, st: _Styles) -> list[str]:  # noqa: ANN001
    """The "Form fields" and "Checkboxes" sheets (each only when present). Returns their names."""
    from .fields_export import (
        checkbox_headers,
        checkbox_rows,
        form_headers,
        form_label,
        form_rows,
        has_checkboxes,
        has_form_fields,
        yes_no,
    )

    names: list[str] = []
    if has_form_fields(fields):
        ws = wb.create_sheet(form_label(t, "form_fields")[:31])
        _header(ws, form_headers(t), (30, 40, 8, 60), st)
        for r, row in enumerate(form_rows(fields), start=2):
            set_text(ws.cell(r, 1), row.label)
            set_text(ws.cell(r, 2), row.value)
            if row.page is not None:
                ws.cell(r, 3).value = row.page
            set_text(ws.cell(r, 4), row.evidence)
        names.append(ws.title)
    if has_checkboxes(fields):
        ws = wb.create_sheet(form_label(t, "checkboxes")[:31])
        _header(ws, checkbox_headers(t), (28, 40, 10, 8, 12), st)
        rows = checkbox_rows(fields)
        for r, row in enumerate(rows, start=2):
            set_text(ws.cell(r, 1), row.group)
            set_text(ws.cell(r, 2), row.label)
            set_text(ws.cell(r, 3), yes_no(row.checked, t))
            if row.page is not None:
                ws.cell(r, 4).value = row.page
            set_text(ws.cell(r, 5), yes_no(row.corrected, t))
        note = ws.cell(len(rows) + 3, 1)  # below the list, after an empty row
        set_text(note, form_label(t, "checkbox_note"))
        note.font = Font(italic=True)
        names.append(ws.title)
    return names


def _write_contents(ws, name: str, result: Mapping[str, Any], fields: Mapping[str, Any] | None,  # noqa: ANN001
                    table_count: int, entries: list[tuple[str, _TableSheet | None]], t: Labels,
                    st: _Styles) -> None:
    title = ws.cell(1, 1)
    title.style = st.title
    set_text(title, name)
    ws.row_dimensions[1].height = 22
    info: list[tuple[str, str | int]] = [(t("pages"), len(result.get("pages") or [])), (t("tables"), table_count)]
    if fields is not None:
        from .fields_export import category_label

        info.append((t("document_type"), category_label(fields, t)))
    r = 2
    for label, value in info:
        cell = ws.cell(r, 1)
        cell.style = st.label
        set_text(cell, label)
        if isinstance(value, int):
            ws.cell(r, 2).value = value
            ws.cell(r, 2).alignment = Alignment(horizontal="left")
        else:
            set_text(ws.cell(r, 2), value)
        r += 1
    r += 1
    columns = ("col_sheet", "col_table", "col_page", "col_rows", "col_columns", "col_caption")
    for c, key in enumerate(columns, start=1):
        cell = ws.cell(r, c)
        cell.style = st.header
        set_text(cell, t(key))
    header_row = r
    for sheet_name, sheet in entries:
        r += 1
        link = ws.cell(r, 1)
        set_text(link, sheet_name)
        link.hyperlink = Hyperlink(ref=link.coordinate, location=_sheet_ref(sheet_name), display=sheet_name)
        link.font = st.link_font
        if sheet is None:
            continue
        for c, value in ((2, sheet.span([p.number for p in sheet.parts])), (3, sheet.span([p.page for p in sheet.parts]))):
            ws.cell(r, c).value = value
            ws.cell(r, c).alignment = Alignment(horizontal="right")
        if sheet.parsed:
            ws.cell(r, 4).value = len(sheet.parsed.rows)
            ws.cell(r, 5).value = sheet.parsed.width
        caption = sheet.first.caption or (t("not_grid_index") if not sheet.parsed else "")
        set_text(ws.cell(r, 6), caption)
    ws.freeze_panes = ws.cell(header_row + 1, 1)
    for column, width in zip("ABCDEF", (34, 9, 9, 8, 9, 50)):
        ws.column_dimensions[column].width = width


def write_xlsx(
    job: Mapping[str, Any], result: Mapping[str, Any], tables: list[FoundTable], name: str, out,  # noqa: ANN001
    language: str = "en", fields: Mapping[str, Any] | None = None, *, style: str = "professional",
) -> None:
    t = Labels(language)
    wb = Workbook()
    placeholder = wb.active
    st = _Styles(wb, style)
    tables = [table for table in tables if table.latex]
    sheets = table_sheets(tables, result, t)

    contents = None
    if len(sheets) >= 3 or fields is not None or not sheets:
        contents = wb.create_sheet(t("contents")[:31])
    reserved: tuple[str, ...] = (contents.title,) if contents is not None else ()
    field_sheets: tuple[str, ...] = ()
    if fields is not None:
        field_sheets = _write_fields(wb, fields, t, st)
        reserved += field_sheets
    prefixes = [sheet_prefix([p.number for p in s.parts], [p.page for p in s.parts]) for s in sheets]
    names = sheet_names([s.first for s in sheets], t, reserved, [s.name for s in sheets], prefixes)
    for sheet, sheet_name in zip(sheets, names):
        ws = wb.create_sheet(sheet_name)
        if sheet.parsed:
            _write_grid(ws, sheet.parsed, sheet.title, st)
        else:
            _write_not_grid(ws, sheet.first, t, st)
    if contents is not None:
        entries = [(n, None) for n in field_sheets] + list(zip(names, sheets))
        _write_contents(contents, name, result, fields, len(tables), entries, t, st)
    wb.remove(placeholder)
    for ws in wb.worksheets:
        _print_setup(ws)
    wb.active = 0
    wb.properties.creator = "OCR Platform"
    wb.properties.title = clean_text(name)[:255]
    wb.save(out)
