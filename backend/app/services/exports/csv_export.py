"""CSV (.csv): one table per file, RFC 4180 (quotes doubled, CRLF line ends), UTF-8 with a BOM so
Excel reads accents correctly. Cells a spreadsheet would run as a formula get a leading apostrophe
(see ``csv_cell``). Merged cells keep their text in the first cell of the merged area.

Tables are numbered like the review page: every Table element in reading order. A table that
cannot be read as a grid has no CSV (``table=N`` for it -> ExportUnavailable("no_tables")), and the
ZIP of all tables contains only the readable ones, keeping their numbers (table-1, table-3, ...).

When the job has key information, the csv export (without ``table``) is the key information instead:
one CSV (``<base>-ocr-key-information.csv``), or with line items, form fields or checkboxes a ZIP
(``<base>-ocr-key-information.zip``) of ``key-information.csv`` plus ``line-items.csv``,
``form-fields.csv`` and ``checkboxes.csv`` (each only when present). Single tables stay available
with ``table=N``."""

from __future__ import annotations

import re
import zipfile

from .common import FoundTable

BOM = "﻿"
_RISKY = re.compile(r"^[=+\-@\t\r]")
_PLAIN_NUMBER = re.compile(r"^[+-]?\d[\d,.\s]*%?$")


def csv_cell(value: str) -> str:
    """One CSV cell: formula guard, then quoting (port of exportResult.ts ``csvCell``)."""
    cell = value
    if _RISKY.match(cell) and not _PLAIN_NUMBER.match(cell):
        cell = "'" + cell
    if re.search(r'[",\n\r]', cell):
        return '"' + cell.replace('"', '""') + '"'
    return cell


def rows_to_csv(rows: list[list[str]]) -> str:
    width = max((len(r) for r in rows), default=0)
    return "\r\n".join(",".join(csv_cell(c) for c in row + [""] * (width - len(row))) for row in rows)


def table_csv_bytes(table: FoundTable) -> bytes:
    return (BOM + rows_to_csv(table.parsed.rows) + "\r\n").encode("utf-8")


def table_csv_name(base: str, number: int) -> str:
    return f"{base}-ocr-table-{number}.csv"


def write_tables_zip(tables: list[FoundTable], base: str, out) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for table in tables:
            if table.parsed:
                archive.writestr(table_csv_name(base, table.number), table_csv_bytes(table))


# ── Key information ─────────────────────────────────────────────────────────

KEY_INFORMATION_CSV = "key-information.csv"
LINE_ITEMS_CSV = "line-items.csv"
FORM_FIELDS_CSV = "form-fields.csv"
CHECKBOXES_CSV = "checkboxes.csv"


def _bytes(rows: list[list[str]]) -> bytes:
    return (BOM + rows_to_csv(rows) + "\r\n").encode("utf-8")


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
