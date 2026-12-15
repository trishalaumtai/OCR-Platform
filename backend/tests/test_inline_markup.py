"""Inline markup the OCR service passes through (contract: "Inline markup nemotron-parse emits
(**bold**, <sup>) passes through") is read as plain text. The strings are the live model's output
for a synthetic invoice (2026-12-14)."""

from __future__ import annotations

import pytest

from app.services.exports.common import element_text, parse_latex_table, strip_inline_markup
from app.services.fields.rules import extract_fields

from .test_fields_rules import NOW, job_of


@pytest.mark.parametrize(
    ("raw", "plain"),
    [
        ("**TAX INVOICE**", "TAX INVOICE"),
        ("_**Total:**_**RM 45.00**_", "Total:RM 45.00"),
        ("**a** and **b**", "a and b"),
        ("***both***", "both"),
        ("*italic* text", "italic text"),
        ("an _emphasised_ word", "an emphasised word"),
        ("x<sup>2</sup> and H<sub>2</sub>O", "x2 and H2O"),
        # Left alone: not markup.
        ("Invoice No:INV-TEST-0042", "Invoice No:INV-TEST-0042"),
        ("file_name_here", "file_name_here"),
        ("Name: ______", "Name: ______"),
        ("2*3*4 = 24", "2*3*4 = 24"),
        ("a \\_b\\_ c", "a \\_b\\_ c"),
        ("* ", "* "),  # a footnote mark
        ("______", "______"),  # a form's fill-in line
        # Bold around nothing: the OCR's blank cell beside a bold section heading reads as empty.
        ("**", ""),
        ("**** ", ""),
        ("** **", ""),
    ],
)
def test_strip_inline_markup(raw, plain):
    assert strip_inline_markup(raw) == plain


def test_formulas_and_tables_keep_their_latex():
    formula = {"type": "Formula", "text": r"\( a_1 * b_2 = **c** \)"}
    table = {"type": "Table", "text": "\\begin{tabular}{l}\n**Qty** \\\\\n\\end{tabular}"}
    assert element_text(formula) == formula["text"]
    assert element_text(table) == table["text"]
    assert element_text({"type": "Title", "text": "**TAX INVOICE**"}) == "TAX INVOICE"


def test_bold_table_headers_are_read():
    table = (
        "\\begin{tabular}{cccc}\n**Description** & **Qty** & **Unit Price** & **Amount**\\\\\n"
        "A4 Notebook & 10 & 2.50 & 25.00\\\\\nBlue Pen & 20 & 1.00 & 20.00\\\\\n\\end{tabular}"
    )
    assert parse_latex_table(table).rows[0] == ["Description", "Qty", "Unit Price", "Amount"]


def test_live_invoice_gives_total_and_line_items():
    table = (
        "\\begin{tabular}{cccc}\n**Description** & **Qty** & **Unit Price** & **Amount**\\\\\n"
        "A4 Notebook & 10 & 2.50 & 25.00\\\\\nBlue Pen & 20 & 1.00 & 20.00\\\\\n\\end{tabular}"
    )
    job = job_of([
        ("Title", "**TAX INVOICE**"),
        ("Text", "**Kedai Contoh Sdn Bhd**"),
        ("Text", "Invoice No:INV-TEST-0042"),
        ("Text", "Invoice Date:15/03/2026"),
        ("Table", table),
        ("Text", "_**Total:**_**RM 45.00**_"),
    ])
    fields = extract_fields(job, "invoice", [], now=NOW)
    values = {i["key"]: [v["value"] for v in i["values"]] for i in fields["items"]}
    assert values["total_amount"] == ["RM 45.00"]
    assert values["supplier_name"] == ["Kedai Contoh Sdn Bhd"]
    assert [r["description"] for r in fields["line_items"]["rows"]] == ["A4 Notebook", "Blue Pen"]


def test_blank_bold_cells_of_a_section_heading_row_are_empty_in_csv_and_excel():
    """Seen in a bank's annual report: the OCR wrote "**" in the blank cells beside the bold section
    heading "Financial Ratios (%)"; Excel and CSV showed "**" instead of an empty cell."""
    import csv
    import io

    import openpyxl

    from app.services.exports import ExportSource, write_export

    latex = ("\\begin{tabular}{lrr}\nKey Highlights & 2024 & 2023 \\\\\n"
             "**Financial Ratios (\\%)** & ** & ** \\\\\nTier 1 ratio & **15.8** & 15.9 \\\\\n\\end{tabular}")
    assert parse_latex_table(latex).rows[1] == ["Financial Ratios (%)", "", ""]
    job = {"id": "j", "status": "done", "corrections": {}, "file": {"name": "report.pdf"},
           "result": {"document_name": "report.pdf", "page_count": 1, "warnings": [],
                      "pages": [{"page_number": 0, "elements": [
                          {"type": "Table", "text": latex, "bbox": [0.1, 0.1, 0.9, 0.5]}]}]}}
    out = io.BytesIO()
    write_export(ExportSource(job=job, original_path=None), "csv", out, table=1)
    rows = list(csv.reader(io.StringIO(out.getvalue().decode("utf-8-sig"))))
    assert rows[1] == ["Financial Ratios (%)", "", ""]
    out = io.BytesIO()
    write_export(ExportSource(job=job, original_path=None), "xlsx", out)
    values = [c.value for row in openpyxl.load_workbook(out).worksheets[0].iter_rows() for c in row]
    assert "**" not in values and "Financial Ratios (%)" in values
