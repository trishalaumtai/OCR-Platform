"""Shared helpers for the export QA tests: write a fixture in a format, open the file with a real
reader, and get its visible text (so content checks work the same way for every format)."""

from __future__ import annotations

import csv
import html
import io
import json
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from app.services.exports import ExportSource, write_export

from .fixtures import Fixture


def export(fixture: Fixture, fmt: str, *, style="professional", language="en", original: Path | None = None,
           table: int | None = None, repeats: str = "leave_out"):
    """(bytes, ExportInfo) for one fixture and format."""
    out = io.BytesIO()
    source = ExportSource(job=fixture.job, original_path=original, crops=fixture.crops, language=language, style=style,
                          repeats=repeats)
    info = write_export(source, fmt, out, table=table)
    return out.getvalue(), info


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self._skip += 1
        if tag in ("p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "figcaption", "td", "th"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_text(data: str) -> str:
    parser = _Text()
    parser.feed(data)
    return "".join(parser.parts)


def docx_text(data: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def xlsx_values(data: bytes) -> list[str]:
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data))
    values = []
    for sheet in book.worksheets:
        for row in sheet.iter_rows(values_only=True):
            values.extend("" if v is None else str(v) for v in row)
    return values


def zip_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return "\n".join(
            archive.read(n).decode("utf-8-sig", "replace") for n in archive.namelist()
            if n.endswith((".csv", ".json", ".md", ".txt", ".html", ".tex"))
        )


def visible_text(fmt: str, data: bytes) -> str:
    """The text a reader sees in the file (markup removed, entities decoded)."""
    if fmt == "docx":
        return docx_text(data)
    if fmt == "xlsx":
        return "\n".join(xlsx_values(data))
    if data[:2] == b"PK":
        return zip_text(data)
    text = data.decode("utf-8-sig")
    if fmt == "html":
        return html_text(text)
    if fmt == "json":
        return json.dumps(json.loads(text), ensure_ascii=False)
    if fmt == "md":
        return html.unescape(text).replace("\\", "")
    return text


def csv_rows(data: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def squash(text: str) -> str:
    """Whitespace-insensitive form for "is this text present" checks (formats wrap lines)."""
    return re.sub(r"\s+", " ", text)
