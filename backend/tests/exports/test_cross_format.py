"""Cross-format checks over the T01–T24 fixtures: every format either writes a file that opens and
holds the document's content (with corrections, without private ids or replaced text), or refuses
with a clear reason. Format-specific layout checks live in the per-format test files."""

from __future__ import annotations

import pytest

from app.services.exports import ExportUnavailable, availability

from .fixtures import PRIVATE, all_fixtures
from .harness import export, squash, visible_text

FIXTURES = {f.id: f for f in all_fixtures()}
# Formats that carry the document's readable text (PDF needs an original file: test_pdf_export).
TEXT_FORMATS = ["docx", "txt", "md", "json", "html"]


def ids(params):
    return [f"{fid}-{fmt}" for fid, fmt in params]


CASES = [(fid, fmt) for fid in FIXTURES for fmt in TEXT_FORMATS]


@pytest.mark.parametrize("fid, fmt", CASES, ids=ids(CASES))
def test_text_formats_keep_the_content(fid, fmt):
    fixture = FIXTURES[fid]
    reasons = availability(fixture.job, original_available=False)
    if reasons[fmt] is not None:
        with pytest.raises(ExportUnavailable):
            export(fixture, fmt)
        assert not fixture.text, f"{fmt} refused ({reasons[fmt]}) a document with text"
        return
    data, info = export(fixture, fmt)
    assert data, "empty file"
    text = squash(visible_text(fmt, data))
    missing = [t for t in fixture.text if squash(t) not in text]
    assert not missing, f"{fmt} lost: {missing}"
    if fmt != "json":  # the full data keeps the original OCR text beside each correction, on purpose
        leaked = [t for t in fixture.absent if t in text]
        assert not leaked, f"{fmt} contains replaced or invented text: {leaked}"
    raw = data.decode("utf-8", "replace") if fmt != "docx" else text
    assert not [p for p in PRIVATE if p in raw], "private ids or paths in the file"


TABLE_CASES = [(fid, fmt) for fid, f in FIXTURES.items() if f.tables for fmt in ("xlsx", "csv")]


@pytest.mark.parametrize("fid, fmt", TABLE_CASES, ids=ids(TABLE_CASES))
def test_table_formats_keep_every_cell(fid, fmt):
    fixture = FIXTURES[fid]
    data, _ = export(fixture, fmt)
    text = visible_text(fmt, data)
    numbers = set()
    if fmt == "xlsx":  # Excel keeps numbers as numbers (shown with their format): compare values
        numbers = {v for v in (as_number(x) for x in xlsx_raw(data)) if v is not None}
    for table in fixture.tables:
        for row in table:
            for cell in row:
                if not cell or fid == "T24":  # T24's cells are neutralised on purpose (test_export_security)
                    continue
                kept = cell in text or (as_number(cell) is not None and as_number(cell) in numbers)
                assert kept, f"{fmt} lost cell {cell!r}"


def as_number(value):
    """A cell as a number when it reads as one ("1,254.50" -> 1254.5, "(742.10)" -> -742.1, "40.8%" -> 0.408)."""
    if isinstance(value, (int, float)):
        return round(float(value), 6)
    text = str(value).strip().replace(",", "")
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    percent = text.endswith("%")
    text = text.rstrip("%")
    try:
        number = float(text)
    except ValueError:
        return None
    number = -number if negative else number
    return round(number / 100 if percent else number, 6)


def xlsx_raw(data: bytes) -> list:
    import io

    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data))
    return [v for sheet in book.worksheets for row in sheet.iter_rows(values_only=True) for v in row if v is not None]


def test_the_empty_document_is_refused_clearly():
    fixture = FIXTURES["T21"]
    reasons = availability(fixture.job, original_available=False)
    for fmt in ("docx", "txt", "md", "html", "tex", "xlsx", "csv", "images"):
        assert reasons[fmt] in ("no_text", "no_tables", "no_images"), (fmt, reasons[fmt])
    assert reasons["json"] is None  # the full data is always available
