"""Finding 1.1: LaTeX left in table cells. Synthetic tables shaped like the live OCR output:
line breaks written as \\linebreak{} inside header cells, and a header cell \\thead{...} the OCR
never closed, which used to pull every following row into that one cell."""

from app.services.exports.common import parse_latex_table
from app.services.exports.latex import is_safe_table


def _no_markup(rows: list[list[str]]) -> bool:
    return not any(ch in cell for row in rows for cell in row for ch in "\\{}&")


def test_linebreak_inside_header_cells_reads_as_a_space():
    parsed = parse_latex_table(
        "\\begin{tabular}{lll}\n"
        "\\thead{Item \\linebreak{}name} & \\thead{Unit\\linebreak price} & Qty\\newline{}ordered \\\\\n"
        "Pen & 2.00 & 3 \\\\\n"
        "\\end{tabular}"
    )
    assert parsed is not None
    assert parsed.rows == [["Item name", "Unit price", "Qty ordered"], ["Pen", "2.00", "3"]]


def test_unclosed_header_cell_does_not_swallow_the_rest_of_the_table():
    latex = (
        "\\begin{tabular}{lllll}\n"
        "\\thead{} & \\thead{Year \\linebreak{}one} & \\thead{Year \\linebreak{}two} & "
        "\\thead{Year \\linebreak{}three} & \\thead{Year \\linebreak{}\\\\\n"
        "A & 1 & 2 & 3 & 4 \\\\\n"
        "B & 5 & 6 & 7 & 8 \\\\\n"
        "\\end{tabular}"
    )
    parsed = parse_latex_table(latex)
    assert parsed is not None
    assert parsed.rows == [
        ["", "Year one", "Year two", "Year three", "Year"],
        ["A", "1", "2", "3", "4"],
        ["B", "5", "6", "7", "8"],
    ]
    assert _no_markup(parsed.rows)


def test_stray_closing_brace_is_dropped():
    parsed = parse_latex_table("\\begin{tabular}{ll}\nA} & 1 \\\\\nB & 2 \\\\\n\\end{tabular}")
    assert parsed is not None
    assert parsed.rows == [["A", "1"], ["B", "2"]]


def test_layout_switches_left_in_cells_are_removed():
    parsed = parse_latex_table(
        "\\begin{tabular}{ll}\n\\centering Name & \\raggedright\\arraybackslash Total \\\\\nA & 1 \\\\\n\\end{tabular}"
    )
    assert parsed is not None
    assert parsed.rows == [["Name", "Total"], ["A", "1"]]


def test_balanced_tables_are_unchanged_including_makecell_breaks():
    parsed = parse_latex_table(
        "\\begin{tabular}{ll}\n\\makecell{Two\\\\lines} & B \\\\\n1 & 2 \\\\\n\\end{tabular}"
    )
    assert parsed is not None
    assert parsed.rows == [["Two lines", "B"], ["1", "2"]]


def test_double_backslash_before_newline_word_stays_a_row_break():
    parsed = parse_latex_table("\\begin{tabular}{l}\nA \\\\newline \\\\\n\\end{tabular}")
    assert parsed is not None
    assert parsed.rows == [["A"], ["newline"]]


def test_linebreak_is_allowed_in_a_table_written_as_it_is():
    assert is_safe_table("\\begin{tabular}{ll} \\thead{A\\linebreak{}B} & $x^2$ \\\\ \\end{tabular}")
