"""Finding 1.5: a title read as a table's first row, and whole paragraphs read as its last rows,
move out of the table in the written exports. Synthetic tables only."""

from __future__ import annotations

import csv
import io
import json

from openpyxl import load_workbook

from app.services.exports.common import parse_latex_table, split_table_edges
from tests.test_exports import el, export, job_of, page

PARAGRAPH = (
    "The board declared a first interim dividend of two sen per share for the financial year, "
    "payable to shareholders on the register at the close of business on the entitlement date."
)

STATEMENT = (
    "\\begin{tabular}{|l|r|r|}\n\\hline\n"
    "\\multicolumn{3}{|c|}{SUMMARY STATEMENT OF CASH FLOWS} \\\\\n\\hline\n"
    "Item & 2024 & 2023 \\\\\n\\hline\n"
    "Operating & 1,200 & 900 \\\\\n"
    "Investing & -300 & -250 \\\\\n\\hline\n"
    "\\multicolumn{3}{l}{Interim dividend} \\\\\n"
    f"{PARAGRAPH} & & \\\\\n"
    f"{PARAGRAPH} & & \\\\\n\\hline\n"
    "\\end{tabular}"
)


def _split(elements: list[dict]) -> list[dict]:
    return split_table_edges({"pages": [page(0, elements)]})["pages"][0]["elements"]


def test_title_row_becomes_caption_and_paragraphs_follow_the_table():
    out = _split([el("Section-header", "Statements"), el("Table", STATEMENT), el("Text", "Next")])
    assert [e["type"] for e in out] == ["Section-header", "Caption", "Table", "Section-header", "Text", "Text", "Text"]
    assert out[1]["text"] == "SUMMARY STATEMENT OF CASH FLOWS"
    assert out[3]["text"] == "Interim dividend"
    assert out[4]["text"] == PARAGRAPH and out[5]["text"] == PARAGRAPH
    table = parse_latex_table(out[2]["text"])
    assert table is not None
    assert table.rows == [["Item", "2024", "2023"], ["Operating", "1,200", "900"], ["Investing", "-300", "-250"]]
    assert out[2]["text"].count("\\hline") == STATEMENT.count("\\hline")  # the table keeps its lines
    assert out[2]["bbox"] and "bbox" not in out[1]  # new elements are text, not page regions


def test_existing_caption_stays_directly_before_the_table():
    out = _split([el("Caption", "Table 4"), el("Table", STATEMENT)])
    assert [e["type"] for e in out[:3]] == ["Text", "Caption", "Table"]
    assert out[1]["text"] == "Table 4"


def test_ordinary_tables_and_section_rows_are_left_alone():
    section_rows = (
        "\\begin{tabular}{lrr}\nItem & 2024 & 2023 \\\\\nRevenue & 5 & 4 \\\\\n"
        "\\multicolumn{3}{l}{Expenses} \\\\\nRent & 1 & 1 \\\\\nShort note & & \\\\\n\\end{tabular}"
    )
    two_rows = "\\begin{tabular}{ll}\n\\multicolumn{2}{c}{TITLE} \\\\\nA & B \\\\\n\\end{tabular}"
    elements = [el("Table", section_rows), el("Table", two_rows), el("Table", "not a table")]
    out = _split(elements)
    assert out == elements


def test_stored_result_is_not_changed():
    result = {"pages": [page(0, [el("Table", STATEMENT)])]}
    split_table_edges(result)
    assert result["pages"][0]["elements"][0]["text"] == STATEMENT
    assert len(result["pages"][0]["elements"]) == 1


def test_exports_hold_only_the_table_and_keep_the_text():
    job = job_of([page(0, [el("Table", STATEMENT)])])
    text = export(job, "txt")[0].decode("utf-8")
    assert text.index("SUMMARY STATEMENT OF CASH FLOWS") < text.index("Operating") < text.index("Interim dividend")
    assert text.count(PARAGRAPH) == 2

    rows = list(csv.reader(io.StringIO(export(job, "csv")[0].decode("utf-8-sig"))))
    assert rows[0] == ["Item", "2024", "2023"] and len(rows) == 3

    book = load_workbook(io.BytesIO(export(job, "xlsx")[0]))
    cells = [str(c.value) for ws in book.worksheets for row in ws.iter_rows() for c in row if c.value]
    assert not any(PARAGRAPH in c for c in cells)
    assert "Operating" in cells


def test_json_export_keeps_the_ocr_reading():
    job = job_of([page(0, [el("Table", STATEMENT)])])
    data, _ = export(job, "json")
    assert data.count(b"Interim dividend") >= 1
    elements = json.loads(data)["result"]["pages"][0]["elements"]
    assert len(elements) == 1
