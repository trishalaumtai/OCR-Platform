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
        ("**** ", "**** "),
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
