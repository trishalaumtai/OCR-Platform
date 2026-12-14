"""Excel (.xlsx) with openpyxl.

- Summary sheet: document name, pages, goal, export date, and an index of the tables (sheet
  name, page, rows x columns, caption).
- One sheet per table ("Table 1 (p1)"), never combining unrelated tables. Header row(s) bold and
  frozen; merged cells (``\\multicolumn`` / ``\\multirow``) merged.
- Values: a cell becomes a number only when that is unambiguous ("1,234.50", "-3", "0.5",
  "45%" -> 0.45 shown as a percentage), keeping the displayed decimals. Identifiers with leading
  zeros ("00123"), long digit runs (phone/account numbers), anything with letters, and header cells
  stay text. Dates only for ISO "YYYY-MM-DD". Everything else is text.
- Formula-injection safe: no cell is ever a formula. Text is stored with the string data type
  (openpyxl would otherwise turn "=..." into a formula) and with Excel's quote prefix, so editing
  the cell later does not turn it into one either.
- Key information (when extracted): a "Key information" sheet right after Summary (Field, Value,
  Normalised, Source, Page, Evidence; one row per value, a missing field as one row with an empty
  value and source "Not found") and a "Line items" sheet when line items were found. Values stay
  text exactly as in the document; the normalised column is a number or date cell when unambiguous.
  Then, when present, "Form fields" (Label, Value, Page, Evidence) and "Checkboxes" (Group, Label,
  Ticked Yes/No, Page, Corrected Yes/No) sheets.
- Sheet names, the Summary sheet and notes are English or Malay ("Table 1 (p1)" / "Jadual 1 (h1)").
- Tables keep the review page's numbering (every Table element in reading order). A table that
  cannot be read as a grid gets a sheet with a note and its source text; an empty table gets none.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any, Mapping

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .common import FoundTable, Labels, clean_text

_GROUPED = re.compile(r"^(-)?(\d{1,3}(?:,\d{3})+)(?:\.(\d+))?$")
_PLAIN = re.compile(r"^(-)?(\d+)(?:\.(\d+))?$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
MAX_CELL = 32767  # Excel's limit for one cell's text


def _number_format(grouped: bool, decimals: int, percent: bool = False) -> str:
    fmt = "#,##0" if grouped else "0"
    if decimals:
        fmt += "." + "0" * decimals
    return fmt + ("%" if percent else "")


def parse_number(text: str) -> tuple[float | int, str] | None:
    """(value, number format) when ``text`` is unambiguously a number, else None."""
    s = text.strip()
    percent = s.endswith("%")
    if percent:
        s = s[:-1].rstrip()
    match = _GROUPED.match(s)
    grouped = bool(match)
    if not match:
        match = _PLAIN.match(s)
    if not match:
        return None
    sign, integer, fraction = match.group(1), match.group(2).replace(",", ""), match.group(3) or ""
    if len(integer) > 1 and integer.startswith("0"):
        return None  # "00123", "0123": an identifier, not a number
    if not grouped and not fraction and len(integer) >= 10:
        return None  # phone / account / ID numbers
    if len(integer) + len(fraction) > 15:
        return None  # beyond a double's precision: keep exactly as written
    decimals = len(fraction)
    number: float | int
    if fraction:
        number = float(f"{integer}.{fraction}")
    else:
        number = int(integer)
    if sign:
        number = -number
    if percent:
        return number / 100, _number_format(grouped, decimals, percent=True)
    return number, _number_format(grouped, decimals)


def parse_date(text: str) -> date | None:
    match = _ISO_DATE.match(text.strip())
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def set_text(cell, text: str) -> None:
    """Stores ``text`` as a string cell, never a formula."""
    value = clean_text(text)[:MAX_CELL]
    if not value:
        cell.value = None  # an empty cell, not an empty string
        return
    cell.value = value
    cell.data_type = "s"
    if value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        try:
            cell._style.quotePrefix = 1  # Excel's "treat as text" flag
        except AttributeError:  # pragma: no cover - older openpyxl
            pass


def set_value(cell, text: str) -> None:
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


def sheet_names(tables: list[FoundTable], t: Labels | None = None, reserved: tuple[str, ...] = ()) -> list[str]:
    """Unique sheet names (Excel ignores case) of at most 31 characters."""
    t = t or Labels()
    names: list[str] = []
    used = {t("summary").lower(), *(r.lower() for r in reserved)}
    for table in tables:
        base = t("sheet_name", n=table.number, p=table.page)[:31]
        name, n = base, 2
        while name.lower() in used:
            suffix = f" {n}"
            name = base[: 31 - len(suffix)] + suffix
            n += 1
        used.add(name.lower())
        names.append(name)
    return names


def _write_table(ws, table: FoundTable, t: Labels) -> tuple[int, int]:
    bold = Font(bold=True)
    if not table.parsed:
        set_text(ws.cell(1, 1), t("not_grid_note"))
        ws.cell(1, 1).font = bold
        set_text(ws.cell(2, 1), table.latex)
        ws.cell(2, 1).alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions["A"].width = 100
        return 1, 1
    parsed = table.parsed
    head = parsed.header_rows()
    covered = parsed.covered()
    widths = [8] * parsed.width
    for r, row in enumerate(parsed.rows):
        for c, text in enumerate(row):
            if covered.get((r, c), False) is None:
                continue  # inside a merged area: Excel keeps only the top-left value
            cell = ws.cell(r + 1, c + 1)
            if r < head:
                set_text(cell, text)
                cell.font = bold
            else:
                set_value(cell, text)
            widths[c] = max(widths[c], min(60, len(text) + 2))
    for r0, c0, r1, c1 in parsed.merges:
        ws.merge_cells(start_row=r0 + 1, start_column=c0 + 1, end_row=r1 + 1, end_column=c1 + 1)
    for c, width in enumerate(widths):
        ws.column_dimensions[get_column_letter(c + 1)].width = width
    ws.freeze_panes = ws.cell(head + 1, 1)
    return len(parsed.rows), parsed.width


def _header(ws, headers: list[str], widths: tuple[int, ...]) -> None:
    for c, label in enumerate(headers, start=1):
        set_text(ws.cell(1, c), label)
        ws.cell(1, c).font = Font(bold=True)
    for c, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = width
    ws.freeze_panes = "A2"


def _normalised(cell, text: str, kind: str) -> None:
    if kind in ("amount", "percentage") and parse_number(text) is not None:
        cell.value, cell.number_format = parse_number(text)
    elif kind == "date" and parse_date(text) is not None:
        cell.value, cell.number_format = parse_date(text), "yyyy-mm-dd"
    else:
        set_text(cell, text)


def _write_fields(wb, fields: Mapping[str, Any], t: Labels) -> tuple[str, ...]:
    """The Key information (and Line items) sheets, right after Summary. Returns their names."""
    from .fields_export import has_line_items, key_headers, key_rows, line_item_headers, line_item_rows

    ws = wb.create_sheet(t("key_information")[:31])
    _header(ws, key_headers(t), (28, 36, 16, 30, 8, 60))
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
        _header(items, line_item_headers(t), (40, 12, 14, 14, 8, 8))
        for r, row in enumerate(line_item_rows(fields), start=2):
            set_text(items.cell(r, 1), row[0])
            for c in (1, 2, 3):
                if row[c]:
                    set_value(items.cell(r, c + 1), row[c])
            for c in (4, 5):
                if row[c] is not None:
                    items.cell(r, c + 1).value = row[c]
        names.append(items.title)
    names += _write_forms(wb, fields, t)
    return tuple(names)


def _write_forms(wb, fields: Mapping[str, Any], t: Labels) -> list[str]:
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
        _header(ws, form_headers(t), (30, 40, 8, 60))
        for r, row in enumerate(form_rows(fields), start=2):
            set_text(ws.cell(r, 1), row.label)
            set_text(ws.cell(r, 2), row.value)
            if row.page is not None:
                ws.cell(r, 3).value = row.page
            set_text(ws.cell(r, 4), row.evidence)
        names.append(ws.title)
    if has_checkboxes(fields):
        ws = wb.create_sheet(form_label(t, "checkboxes")[:31])
        _header(ws, checkbox_headers(t), (28, 40, 10, 8, 12))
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


def write_xlsx(
    job: Mapping[str, Any], result: Mapping[str, Any], tables: list[FoundTable], name: str, out,
    language: str = "en", fields: Mapping[str, Any] | None = None,
) -> None:
    t = Labels(language)
    wb = Workbook()
    summary = wb.active
    summary.title = t("summary")
    bold = Font(bold=True)
    goal = job.get("goal")
    tables = [table for table in tables if table.latex]
    info: list[tuple[str, str | int]] = [
        (t("document"), name),
        (t("pages"), len(result.get("pages") or [])),
        (t("goal"), str(goal) if goal else ""),
        (t("exported"), datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
        (t("tables"), len(tables)),
    ]
    if fields is not None:
        from .fields_export import category_label

        info.append((t("document_type"), category_label(fields, t)))
    for r, (label, value) in enumerate(info, start=1):
        set_text(summary.cell(r, 1), label)
        summary.cell(r, 1).font = bold
        if isinstance(value, int):
            summary.cell(r, 2).value = value
        else:
            set_text(summary.cell(r, 2), value)
    start = len(info) + 2
    if tables:
        columns = ("col_table", "col_sheet", "col_page", "col_rows", "col_columns", "col_caption")
        for c, key in enumerate(columns, start=1):
            set_text(summary.cell(start, c), t(key))
            summary.cell(start, c).font = bold
    reserved: tuple[str, ...] = ()
    if fields is not None:
        reserved = _write_fields(wb, fields, t)
    for table, sheet_name in zip(tables, sheet_names(tables, t, reserved)):
        ws = wb.create_sheet(sheet_name)
        rows, cols = _write_table(ws, table, t)
        r = start + 1 + tables.index(table)
        summary.cell(r, 1).value = table.number
        set_text(summary.cell(r, 2), sheet_name)
        summary.cell(r, 3).value = table.page
        summary.cell(r, 4).value = rows
        summary.cell(r, 5).value = cols
        set_text(summary.cell(r, 6), table.caption or (t("not_grid_index") if not table.parsed else ""))
    for column, width in zip("ABCDEF", (12, 40, 8, 8, 10, 50)):
        summary.column_dimensions[column].width = width
    wb.properties.creator = "OCR Platform"
    wb.properties.title = clean_text(name)[:255]
    wb.save(out)
