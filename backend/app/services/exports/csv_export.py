"""CSV (.csv): one table per file, RFC 4180 (quotes doubled, fields with a comma, quote or line break
quoted, CRLF line ends), UTF-8 with a BOM so Excel reads accents correctly. No styling, no title
rows, no invented headers: a file holds exactly the table's grid. Every row of a file has the same
number of columns, and empty cells stay empty.

- Formula guard: a cell a spreadsheet would run as a formula (starting with = + - @ tab or CR) and
  that is not a plain number gets a leading apostrophe (see ``csv_cell``); "-45.00", "-12%" and a
  lone "-" (an empty-value placeholder, which no spreadsheet evaluates) stay as they are.
- Merged cells: the text stays in the top-left cell of the merged area and the other cells of the
  area are empty (the same grid the Excel export writes before merging). Spanned header text is not
  repeated: repeating it would invent values that look like separate cells (and, in data rows,
  would double totals when summed).
- Values are written exactly as recognised ("(742,118.25)", "0012345", "01/01/2025" are not
  converted).
- A table that the OCR service split across pages stays one CSV per page part, each with its own
  header row (CSV files are numbered like the review page; the Excel export combines such parts).

Tables are numbered like the review page: every Table element in reading order. A table that
cannot be read as a grid has no CSV (``table=N`` for it -> ExportUnavailable("no_tables")), and a
ZIP of tables contains only the readable ones, keeping their numbers (table-1, table-3, ...).

File names: one table alone -> ``<base>-ocr.csv`` (``table=N`` -> ``<base>-ocr-table-N.csv``).
Several tables -> ``<base>-ocr-tables.zip`` of ``<base>-ocr-table-N[-<title>].csv``, where
``<title>`` is a slug of the table's caption (without its "Table 1:" label), else of the heading
directly before the table, else of a short paragraph directly before it that introduces it (three words
or more ending with ":", "The movement in advances is as follows:"), when there is one.

Key information (when extracted): without tables, one CSV (``<base>-ocr-key-information.csv``), or
with line items, form fields or checkboxes a ZIP (``<base>-ocr-key-information.zip``). With tables
too, a ZIP ``<base>-ocr-key-information-and-tables.zip``. In both ZIPs the files are
``<base>-ocr-key-information.csv`` plus ``-line-items.csv``, ``-form-fields.csv`` and
``-checkboxes.csv`` (each only when present), then one CSV per table as above."""

from __future__ import annotations

import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import Any, Mapping

from .common import FoundTable, element_text, raw_type, strip_inline_markup

BOM = "﻿"
_RISKY = re.compile(r"^[=+\-@\t\r]")
_PLAIN_NUMBER = re.compile(r"^[+-]?\d[\d,.\s]*%?$")


def csv_cell(value: str) -> str:
    """One CSV cell: formula guard, then quoting (port of exportResult.ts ``csvCell``)."""
    cell = value
    if _RISKY.match(cell) and not _PLAIN_NUMBER.match(cell) and cell != "-":  # a lone "-" is a placeholder
        cell = "'" + cell
    if re.search(r'[",\n\r]', cell):
        return '"' + cell.replace('"', '""') + '"'
    return cell


def rows_to_csv(rows: list[list[str]]) -> str:
    width = max((len(r) for r in rows), default=0)
    return "\r\n".join(",".join(csv_cell(c) for c in row + [""] * (width - len(row))) for row in rows)


def _bytes(rows: list[list[str]]) -> bytes:
    return (BOM + rows_to_csv(rows) + "\r\n").encode("utf-8")


def table_csv_bytes(table: FoundTable) -> bytes:
    return _bytes(table.parsed.rows)


# ── Table titles and page context (shared with the Excel export) ────────────

_FURNITURE = ("page-header", "page-footer", "footnote")
_TABLE_LABEL = re.compile(
    r"^\s*(?:table|tab\.|jadual)\s*(?:\d+[A-Za-z]?(?:[.\-]\d+)*|[IVXivx]+\b)\s*(?:[:.\-–—)]\s*|\s+(?=\S))",
    re.IGNORECASE,
)
DESCRIPTION_MAX = 120  # a paragraph this short, directly before a table, can name it
_DESCRIPTION_WORDS = 3  # ... when it introduces the table: three words or more, ending with ":"
_CONTINUED = re.compile(r"\b(?:cont(?:inued|'d|\.)?|sambungan|bersambung)\b", re.IGNORECASE)


@dataclass(frozen=True)
class TableContext:
    """Where a Table element sits on its page (same order as ``collect_tables``)."""

    # A Title / Section-header directly before the table, else a short paragraph directly before it
    # that introduces it: at most DESCRIPTION_MAX characters, three words or more, ending with ":"
    # ("The movement in advances is as follows:"). A label line such as "Bill To: Syarikat Contoh"
    # or "Customer Ali" (an invoice's or receipt's details) never names a table. None if neither.
    heading: str | None
    first_on_page: bool  # nothing but page furniture (and its own caption) before it on the page
    last_on_page: bool  # nothing but page furniture after it on the page


def _is_content(element: Mapping[str, Any]) -> bool:
    if raw_type(element) in _FURNITURE:
        return False
    return element.get("type") == "Picture" or bool(element_text(element).strip())


def table_contexts(result: Mapping[str, Any]) -> list[TableContext]:
    contexts: list[TableContext] = []
    for page in result.get("pages") or []:
        elements = page.get("elements") or []
        for index, element in enumerate(elements):
            if element.get("type") != "Table":
                continue
            before = [e for e in elements[:index] if _is_content(e)]
            if before and before[-1] is elements[index - 1] and before[-1].get("type") == "Caption":
                before = before[:-1]  # its own caption
            after = [e for e in elements[index + 1:] if _is_content(e)]
            previous = elements[index - 1] if index > 0 else None
            heading = None
            if previous is not None and previous.get("type") in ("Title", "Section-header"):
                heading = element_text(previous).strip() or None
            elif previous is not None and previous.get("type") == "Text" and _is_content(previous):
                text = " ".join(strip_inline_markup(element_text(previous)).split())
                introduces = text.endswith(":") and len(text.split()) >= _DESCRIPTION_WORDS
                heading = text if introduces and len(text) <= DESCRIPTION_MAX else None
            contexts.append(TableContext(heading, not before, not after))
    return contexts


def is_continued_caption(caption: str | None) -> bool:
    return bool(caption and _CONTINUED.search(caption))


def short_title(table: FoundTable, context: TableContext | None) -> str | None:
    """The table's name without its number label: "Table 1: Staff directory" -> "Staff directory";
    else the heading (or short introducing paragraph) directly before it; else None. Bold and
    italic markers are dropped ("**Notes**" -> "Notes")."""
    if table.caption:
        caption = strip_inline_markup(table.caption)
        rest = _TABLE_LABEL.sub("", caption, count=1).strip()
        return re.sub(r"\s+", " ", rest or caption).strip() or None
    if context is not None and context.heading:
        return re.sub(r"\s+", " ", strip_inline_markup(context.heading)).strip() or None
    return None


def slug(text: str | None, limit: int = 40) -> str:
    """"Budget versus actual (RM)" -> "budget-versus-actual-rm" (ASCII, for file names)."""
    if not text:
        return ""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    words = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if len(words) > limit:
        words = words[:limit].rsplit("-", 1)[0] if "-" in words[:limit] else words[:limit]
    return words.strip("-")


def table_csv_name(base: str, number: int, title: str | None = None) -> str:
    tail = slug(title)
    return f"{base}-ocr-table-{number}{'-' + tail if tail else ''}.csv"


def table_files(tables: list[FoundTable], base: str, result: Mapping[str, Any] | None = None) -> list[tuple[str, bytes]]:
    """(name, bytes) for every table that is a grid, named with its number and title."""
    contexts = table_contexts(result) if result is not None else []
    files = []
    for index, table in enumerate(tables):
        if table.parsed:
            context = contexts[index] if index < len(contexts) else None
            files.append((table_csv_name(base, table.number, short_title(table, context)), table_csv_bytes(table)))
    return files


def write_zip(files: list[tuple[str, bytes]], out) -> None:  # noqa: ANN001
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files:
            archive.writestr(name, data)


def write_tables_zip(tables: list[FoundTable], base: str, out, result: Mapping[str, Any] | None = None) -> None:  # noqa: ANN001
    write_zip(table_files(tables, base, result), out)


# ── Key information ─────────────────────────────────────────────────────────

KEY_INFORMATION_CSV = "key-information.csv"
LINE_ITEMS_CSV = "line-items.csv"
FORM_FIELDS_CSV = "form-fields.csv"
CHECKBOXES_CSV = "checkboxes.csv"


def key_information_files(fields, t) -> list[tuple[str, bytes]]:  # noqa: ANN001
    """[("key-information.csv", ...), ("line-items.csv", ...)?, ("form-fields.csv", ...)?,
    ("checkboxes.csv", ...)?]: one row per value (pages one-based, a field with no value -> one row
    with an empty value and source "Not found"); the header row and the field/source labels are in
    the export's language. Checkboxes: Group, Label, Ticked (Yes/No), Page, Corrected (Yes/No)."""
    from .fields_export import (
        checkbox_headers,
        checkbox_rows,
        form_headers,
        form_rows,
        has_checkboxes,
        has_form_fields,
        has_line_items,
        key_headers,
        key_rows,
        line_item_headers,
        line_item_rows,
        yes_no,
    )

    def text(value) -> str:  # noqa: ANN001
        return "" if value is None else str(value)

    rows = [key_headers(t)] + [
        [r.field, r.value, r.normalised, r.source, text(r.page), r.evidence] for r in key_rows(fields, t)
    ]
    files = [(KEY_INFORMATION_CSV, _bytes(rows))]
    if has_line_items(fields):
        items = [line_item_headers(t)] + [[text(c) for c in row] for row in line_item_rows(fields)]
        files.append((LINE_ITEMS_CSV, _bytes(items)))
    if has_form_fields(fields):
        forms = [form_headers(t)] + [[r.label, r.value, text(r.page), r.evidence] for r in form_rows(fields)]
        files.append((FORM_FIELDS_CSV, _bytes(forms)))
    if has_checkboxes(fields):
        boxes = [checkbox_headers(t)] + [
            [r.group, r.label, yes_no(r.checked, t), text(r.page), yes_no(r.corrected, t)]
            for r in checkbox_rows(fields)
        ]
        files.append((CHECKBOXES_CSV, _bytes(boxes)))
    return files


def key_information_zip_files(fields, t, tables: list[FoundTable], base: str,  # noqa: ANN001
                              result: Mapping[str, Any] | None = None) -> list[tuple[str, bytes]]:
    """The files of the key-information ZIP: the key-information CSVs (named ``<base>-ocr-...``)
    followed by one CSV per table that is a grid."""
    files = [(f"{base}-ocr-{name}", data) for name, data in key_information_files(fields, t)]
    return files + table_files(tables, base, result)
