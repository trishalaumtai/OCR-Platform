"""Finding 1.4: a two-row table header the OCR read as one row ("INDIVIDUAL 30/09/2026 | QUARTER
30/09/2025 | CUMULATIVE ...") is split again in the exports. Synthetic tables only."""

from __future__ import annotations

import io

from openpyxl import load_workbook

from app.services.exports.common import _split_header, parse_latex_table
from tests.test_exports import el, export, job_of, page

MIXED = r"""\begin{tabular}{lllll}
\multirow{2}{*}{\thead{\mbox{}}} & \multicolumn{2}{c}{\thead{INDIVIDUAL 30/09/2026}} & \thead{QUARTER 30/09/2025} & \thead{CUMULATIVE 30/09/2026} & \thead{QUARTER 30/09/2025}\\
\mbox{} & \thead{RM'000} & \thead{RM'000} & \thead{RM'000} & \thead{RM'000}\\
Revenue & \mbox{} & \mbox{} & \mbox{} & \mbox{}\\
- Sales & 12,345 & 11,000 & 45,678 & 40,000\\
\end{tabular}"""


def test_mixed_header_row_becomes_a_merged_group_row_over_the_dates():
    parsed = parse_latex_table(_split_header(MIXED))
    assert parsed.rows[:3] == [
        ["", "INDIVIDUAL QUARTER", "", "CUMULATIVE QUARTER", ""],
        ["", "30/09/2026", "30/09/2025", "30/09/2026", "30/09/2025"],
        ["", "RM'000", "RM'000", "RM'000", "RM'000"],
    ]
    assert (0, 1, 0, 2) in parsed.merges and (0, 3, 0, 4) in parsed.merges
    assert parsed.rows[4] == ["- Sales", "12,345", "11,000", "45,678", "40,000"]  # body untouched


def test_ordinary_headers_are_left_alone():
    plain = r"""\begin{tabular}{lll}
 & \multicolumn{2}{c}{Individual quarter} \\
 & 30/09/2026 & 30/09/2025 \\
Sales & 1 & 2 \\
\end{tabular}"""
    no_cycle = r"""\begin{tabular}{lllll}
 & Q1 2023 & Q2 2024 & Q3 2025 & Q4 2026 \\
Sales & 1 & 2 & 3 & 4 \\
\end{tabular}"""
    years_in_body = r"""\begin{tabular}{lllll}
Item & A & B & C & D \\
Sales & 1 & 2 & 3 & 4 \\
Opening 2024 & Note 2025 & Opening 2024 & Note 2025 & x \\
\end{tabular}"""
    for latex in (plain, no_cycle, years_in_body):
        assert _split_header(latex) is None


def test_excel_export_gets_the_merged_header():
    job = job_of([page(0, [el("Table", MIXED)])])
    ws = load_workbook(io.BytesIO(export(job, "xlsx")[0])).active
    values = [[c.value for c in row] for row in ws.iter_rows()]
    assert ["INDIVIDUAL QUARTER", None, "CUMULATIVE QUARTER", None] in [row[1:5] for row in values]
    assert any(str(r) == "C2:D2" or "INDIVIDUAL" in str(ws.cell(r.min_row, r.min_col).value)
               for r in ws.merged_cells.ranges)
