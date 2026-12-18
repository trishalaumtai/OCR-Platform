"""Excel export over the synthetic fixtures: workbook organisation, values and number formats,
styling presets, print setup and formula-injection safety. Opened with openpyxl (no Excel here, so
these check the file's structure, not how it renders)."""

from __future__ import annotations

import copy
import io
import time
import zipfile

import pytest
from openpyxl import load_workbook

from app.services.exports.common import FoundTable, ParsedTable
from app.services.exports.style import NAVY, ROW_ALT
from app.services.exports.xlsx import parse_number, sheet_names

from .fixtures import FINANCIAL, LEDGER, MERGED_ROWS, STAFF, el, fixture, job_of, long_rows, page, tabular
from .harness import export


def book(fid: str, style: str = "professional", job: dict | None = None):
    f = fixture(fid)
    if job is not None:
        f.job = job
    data, info = export(f, "xlsx", style=style)
    return load_workbook(io.BytesIO(data)), data


def grid(ws, first_row: int = 2) -> list[list]:
    """The table's values below the title row."""
    return [[c.value for c in row] for row in ws.iter_rows(min_row=first_row)]


def rgb(cell) -> str | None:
    return cell.fill.fgColor.rgb[-6:] if cell.fill and cell.fill.fill_type == "solid" else None


def no_formulas(wb, data: bytes) -> None:
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (ws.title, cell.coordinate)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            if name.startswith("xl/worksheets/"):
                raw = archive.read(name)
                assert b"<f>" not in raw and b"<f " not in raw


# ── Workbook organisation ───────────────────────────────────────────────────


def test_t06_one_sheet_per_table_named_from_captions_with_contents():
    wb, _ = book("T06")
    assert wb.sheetnames == ["Contents", "T1 p1 Staff directory", "T2 p1 Asset register", "T3 p1 Budget versus actual"]
    contents = wb["Contents"]
    rows = [[c.value for c in r] for r in contents.iter_rows()]
    index = [r for r in rows if r[0] in wb.sheetnames[1:]]
    assert [r[:5] for r in index] == [["T1 p1 Staff directory", 1, 1, 3, 3], ["T2 p1 Asset register", 2, 1, 3, 3],
                                     ["T3 p1 Budget versus actual", 3, 1, 3, 3]]
    link = next(c for c in contents["A"] if c.value == "T2 p1 Asset register")
    assert link.hyperlink.location == "'T2 p1 Asset register'!A1"
    # Same column count, same page: never combined.
    for name, expected in zip(wb.sheetnames[1:], fixture("T06").tables):
        ws = wb[name]
        assert ws["A1"].value.startswith("Table ")  # the caption as the title row
        assert [[("" if v is None else str(v)) for v in r] for r in grid(ws)][0] == expected[0]
        assert ws.max_row == 1 + len(expected)


def test_sheets_named_after_the_heading_or_the_short_paragraph_introducing_the_table():
    long_text = "This paragraph is far too long to name a table, " * 4
    job = job_of([page(0, [el("Section-header", "**5. Related party transactions**"), el("Table", tabular(STAFF)),
                           el("Text", "*The movement in advances is as follows:*"), el("Table", tabular(STAFF)),
                           el("Text", long_text + ":"), el("Table", tabular(STAFF)),
                           el("Text", "Bill To: Syarikat Contoh"), el("Table", tabular(STAFF)),
                           el("Text", "Customer Ali"), el("Table", tabular(STAFF)),
                           el("Text", "Notes:"), el("Table", tabular(STAFF))])], name="notes.pdf")
    wb, _ = book("T06", job=job)
    # Bold/italic markers dropped; ":" is not allowed in a sheet name. A long paragraph, a label line
    # (an invoice's "Bill To: ...", a name) and a one-word "Notes:" never name a table.
    assert wb.sheetnames == ["Contents", "T1 p1 5. Related party", "T2 p1 The movement in advances",
                             "T3 p1", "T4 p1", "T5 p1", "T6 p1"]
    assert wb["T3 p1"]["A1"].value == "Table 3"


def test_single_table_has_no_contents_sheet():
    wb, _ = book("T03")
    assert wb.sheetnames == ["T1 p1 Statement of profit or"]  # cut at a word within 31 characters
    assert wb["T1 p1 Statement of profit or"]["A1"].value == "Table 1: Statement of profit or loss"


def test_t04_page_parts_combine_into_one_sheet():
    wb, _ = book("T04")
    assert wb.sheetnames == ["T1–3 p1–3 Purchases Register"]  # three parts on pages 1 to 3
    ws = wb.active
    rows = grid(ws)
    assert len(rows) == 301  # 1 header + 300 data rows
    assert rows[0] == long_rows(1)[0]
    assert sum(1 for r in rows if r[0] == "No.") == 1  # repeated headers dropped
    assert [r[0] for r in rows[1:]] == list(range(1, 301))
    assert rows[300][2] == "REF-000300"
    assert ws.freeze_panes == "A3" and ws.auto_filter.ref == "A2:E302"


def test_parts_are_not_combined_without_a_reliable_continuation():
    rows = long_rows(20)
    head, first, second = rows[0], rows[1:11], rows[11:]

    def doc(page_one, page_two):
        return job_of([page(0, page_one), page(1, page_two)], name="parts.pdf")

    table = lambda part: el("Table", tabular([head] + part), (0.05, 0, 0.95, 0.5))  # noqa: E731
    cases = {
        "text after the first part": doc([table(first), el("Text", "Signed: Finance")], [table(second)]),
        "text before the second part": doc([table(first)], [el("Text", "Appendix B"), table(second)]),
        "different header": doc([table(first)], [el("Table", tabular([["A", "B", "C", "D", "E"]] + second))]),
        "different width": doc([table(first)], [el("Table", tabular([head[:4]] + [r[:4] for r in second]))]),
        "its own caption": doc([table(first)], [el("Caption", "Table 2: Returns"), table(second)]),
    }
    for reason, job in cases.items():
        wb, _ = book("T04", job=job)
        assert len([n for n in wb.sheetnames if n != "Contents"]) == 2, reason
    # Pages not consecutive (a page in between): kept apart.
    wb, _ = book("T04", job=job_of([page(0, [table(first)]), page(1, [el("Text", "Notes")]), page(2, [table(second)])],
                                    name="parts.pdf"))
    assert len(wb.sheetnames) == 2
    # Reliable: combined, even with a "continued" caption and page furniture around.
    job = doc([table(first), el("Text", "Page 1", raw_type="page-footer")],
              [el("Text", "Parts Ltd", raw_type="page-header"), el("Caption", "Table 1 (continued)"), table(second)])
    wb, _ = book("T04", job=job)
    assert len(wb.sheetnames) == 1 and wb.active.max_row == 2 + 20


def test_sheet_names_are_cleaned_unique_and_short():
    long = "Quarterly: revenue / costs [draft] * by region and product line"
    parsed = ParsedTable(rows=[["a"]])
    tables = [FoundTable(n, 1, None, parsed, "x") for n in (1, 2, 3, 4)]
    names = sheet_names(tables, reserved=("Contents",), titles=[long, long, "contents", "History"])
    assert all(len(n) <= 31 and not set(n) & set("[]:*?/\\") for n in names)
    assert len({n.lower() for n in names}) == 4 and "contents" not in [n.lower() for n in names]
    # The table number keeps names apart however alike the titles are.
    assert names[0] == "T1 p1 Quarterly revenue costs"
    assert names[1] == "T2 p1 Quarterly revenue costs"
    assert names[2] == "T3 p1 contents" and names[3] == "T4 p1 History"


def test_sheet_names_put_all_caps_titles_in_sentence_case():
    parsed = ParsedTable(rows=[["a"]])
    tables = [FoundTable(4, 5, None, parsed, "x"), FoundTable(5, 6, None, parsed, "x")]
    names = sheet_names(tables, titles=["CONDENSED STATEMENTS OF CASH FLOWS", "Changes in Equity"])
    assert names == ["T4 p5 Condensed statements of", "T5 p6 Changes in Equity"]


def test_key_information_sheets_still_present():
    wb, data = book("T13")
    assert wb.sheetnames == ["Contents", "Key information", "Line items", "T1 p1"]
    contents = [[c.value for c in r] for r in wb["Contents"].iter_rows()]
    assert ["Document type", "Invoice"] in [r[:2] for r in contents]
    assert wb["Key information"]["A1"].value == "Field" and wb["Key information"].freeze_panes == "A2"
    assert grid(wb["T1 p1"])[1][0] == "A4 Paper (ream)"
    no_formulas(wb, data)


# ── Values ──────────────────────────────────────────────────────────────────


def test_t03_negatives_parentheses_percent_and_dash():
    wb, _ = book("T03")
    ws = wb.active
    cells = {ws.cell(r, 1).value: [ws.cell(r, 2), ws.cell(r, 3)] for r in range(3, ws.max_row + 1)}
    revenue, cost, other, margin = cells["Revenue"], cells["Cost of sales"], cells["Other income"], cells["Gross margin"]
    assert revenue[0].value == 1254300.5 and revenue[0].number_format == "#,##0.00_);(#,##0.00)"
    assert cost[0].value == -742118.25 and cost[0].number_format == "#,##0.00_);(#,##0.00)"
    assert other[1].value == "-" and other[1].data_type == "s"
    assert margin[0].value == pytest.approx(0.408) and margin[0].number_format == "0.0%"
    assert cost[0].alignment.horizontal == "right" and ws["A4"].alignment.horizontal == "left"
    assert ws["B2"].alignment.horizontal == "right"  # header of a numeric column
    # Every number reads back as its source text (thousands separators, decimals, parentheses).
    for row in FINANCIAL[1:]:
        for c, text in enumerate(row[1:], start=1):
            assert parse_number(text) is None or cells[row[0]][c - 1].value == parse_number(text)[0]


def test_parse_number_rules():
    assert parse_number("(742,118.25)") == (-742118.25, "#,##0.00_);(#,##0.00)")
    assert parse_number("12.50") == (12.5, "0.00")
    assert parse_number("40.8%") == (pytest.approx(0.408), "0.0%")
    for text in ("(1)", "(a)", "(-5.00)", "RM 12.00", "01/01/2025", "1234567890123456", "0012345", "-", "1?.00"):
        assert parse_number(text) is None, text


def test_t07_leading_zeros_long_ids_and_dates_stay_text():
    wb, _ = book("T07")
    ws = wb.active
    values = grid(ws)
    assert values[0] == LEDGER[0]
    codes = [ws.cell(r, 3) for r in range(3, 8)]
    assert [c.value for c in codes] == ["0012345", "0040001", "0012345", "1234567890123456", "00007"]
    assert all(c.data_type == "s" for c in codes)
    dates = [ws.cell(r, 1) for r in range(3, 8)]
    assert all(c.data_type == "s" and c.value == LEDGER[i + 1][0] for i, c in enumerate(dates))
    assert ws["E3"].value is None and ws["F3"].value is None  # blank, not 0
    assert ws["F7"].value == -45 and ws["F7"].number_format == "0.00"
    assert ws["G3"].value == 10000 and ws["G3"].number_format == "#,##0.00"
    assert ws["E6"].value == 12.5 and ws["E6"].number_format == "0.00"


def test_t19_blank_cells_stay_blank_and_garbled_numbers_stay_text():
    ws = book("T19")[0].active
    assert grid(ws) == [["Item", "Amount"], ["Fees", None], ["Late charge", "1?.00"]]


def test_t20_corrections_are_exported():
    ws = book("T20")[0].active
    assert grid(ws) == [["Action", "Owner"], ["Book venue", "Chong"]]


def test_t24_formula_injection_is_harmless():
    wb, data = book("T24")
    ws = wb.active
    cells = {ws.cell(r, 1).value: ws.cell(r, 2) for r in range(3, ws.max_row + 1)}
    for label in ("Formula", "Plus", "Minus", "At", "Tab"):
        cell = cells[label]
        assert cell.data_type == "s" and cell.quotePrefix, label
    assert cells["Formula"].value.startswith("=HYPERLINK")  # kept exactly, as text
    assert cells["Number"].value == -45 and cells["Number"].data_type == "n"
    no_formulas(wb, data)


def test_every_fixture_table_cell_survives():
    for fid in ("T03", "T05", "T06", "T07", "T13", "T14", "T17", "T19", "T20"):
        wb, _ = book(fid)
        values = {str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value is not None}
        numbers = {round(float(c.value), 6) for ws in wb.worksheets for row in ws.iter_rows() for c in row
                   if isinstance(c.value, (int, float))}
        for table in fixture(fid).tables:
            for row in table:
                for text in row:
                    if not text:
                        continue
                    parsed = parse_number(text)
                    assert text in values or (parsed and round(float(parsed[0]), 6) in numbers), (fid, text)


# ── Structure and styling ───────────────────────────────────────────────────


def test_t05_merged_header_keeps_merges_and_has_no_filter():
    wb, _ = book("T05")
    ws = wb.active
    assert {str(r) for r in ws.merged_cells.ranges} == {"A2:A3", "B2:C2", "D2:E2", "A6:C6"}
    assert ws["A2"].value == "Region" and ws["B2"].value == "Sales (units)" and ws["B3"].value == "2024"
    assert ws.freeze_panes == "A4" and ws.print_title_rows == "$2:$3"
    assert ws.auto_filter.ref is None
    assert ws.tables == {} or len(ws.tables) == 0
    # Same grid as the fixture (merged areas: text in the top-left cell).
    assert [[("" if v is None else v) for v in r] for r in grid(ws)][:2] == MERGED_ROWS[:2]


def test_total_rows_are_bold_with_a_rule():
    ws = book("T05")[0].active
    total = [ws.cell(6, c) for c in (1, 4, 5)]
    assert total[0].value == "Total" and all(c.font.b for c in total)
    assert all(c.border.top.style == "thin" and c.border.top.color.rgb[-6:] == NAVY for c in total)
    assert not ws["A4"].font.b
    ws = book("T14")[0]["T1 p1"]
    last = ws.max_row
    assert ws.cell(last, 1).value == "TOTAL" and ws.cell(last, 1).font.b and ws.cell(last, 3).font.b
    assert ws.cell(last, 3).value == 17.9 and ws.cell(last, 3).number_format == "0.00"


@pytest.mark.parametrize("style", ["professional", "minimal", "original"])
def test_presets_change_presentation_only(style):
    wb, _ = book("T03", style)
    ws = wb.active
    header, band = ws["A2"], ws["A4"]
    assert header.font.b
    if style == "professional":
        assert rgb(header) == NAVY and header.font.color.rgb[-6:] == "FFFFFF"
        assert rgb(band) == ROW_ALT and rgb(ws["A3"]) is None
        assert ws["A1"].font.color.rgb[-6:] == NAVY and ws["A1"].font.sz == 14
    else:
        assert rgb(header) is None and rgb(band) is None
    assert header.alignment.vertical == "center" and header.alignment.wrap_text
    assert ws.sheet_view.showGridLines is not False  # gridlines on in every style (None: Excel's default)
    assert (getattr(ws["A3"].border.left, "style", None) == "thin") is (style != "original")
    professional = grid(book("T03")[0].active)
    assert grid(ws) == professional  # same values in every preset
    assert [ws.cell(r, 2).number_format for r in range(3, 13)] == \
        [book("T03")[0].active.cell(r, 2).number_format for r in range(3, 13)]


def test_autofilter_freeze_and_widths_on_flat_tables():
    ws = book("T06")[0]["T1 p1 Staff directory"]
    assert ws.auto_filter.ref == "A2:C4" and ws.freeze_panes == "A3"
    widths = [ws.column_dimensions[c].width for c in "ABC"]
    assert all(6 <= w <= 50 for w in widths) and widths[0] > widths[2]
    ws = book("T24")[0].active
    assert ws.column_dimensions["B"].width <= 50  # long text wraps instead


def test_t07_print_setup_wide_table():
    ws = book("T07")[0].active
    assert ws.page_setup.orientation == "landscape"
    assert ws.print_title_rows == "$2:$2"
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    assert ws.sheet_properties.pageSetUpPr.fitToPage
    assert book("T03")[0].active.page_setup.orientation == "portrait"


def test_styles_are_shared_not_per_cell():
    wb, _ = book("T04")
    assert len(wb._cell_styles) < 30 and len(wb._fonts) < 10 and len(wb._fills) < 6 and len(wb._borders) < 6
    assert any(s.name == "OCR Header" for s in wb._named_styles)


def test_malay_labels():
    f = copy.deepcopy(fixture("T06"))
    data, _ = export(f, "xlsx", language="ms")
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames[0] == "Kandungan"
    f = copy.deepcopy(fixture("T19"))
    data, _ = export(f, "xlsx", language="ms")
    ws = load_workbook(io.BytesIO(data)).active
    assert ws.title == "T1 p1" and ws["A1"].value == "Jadual 1"


# ── Size and speed ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("fid", ["T04", "T22"])
def test_large_documents_are_quick_and_small(fid):
    f = fixture(fid)
    start = time.perf_counter()
    data, _ = export(f, "xlsx")
    elapsed = time.perf_counter() - start
    print(f"\n{fid} xlsx: {elapsed * 1000:.0f} ms, {len(data) / 1024:.1f} KiB")
    assert elapsed < 10 and len(data) < 200_000
    wb = load_workbook(io.BytesIO(data))
    if fid == "T22":
        assert wb.sheetnames[0] == "Contents" and len(wb.sheetnames) == 11  # 10 tables, none combined


def test_every_sheet_prints_on_a4_one_page_wide():
    """Found by printing the samples through Excel: the Contents and key-information sheets had no
    print setup, so they printed on the printer's default paper with their columns split."""
    import io

    import openpyxl

    from .fixtures import fixture
    from .harness import export

    for fid in ("T03", "T06", "T13", "T14"):
        book = openpyxl.load_workbook(io.BytesIO(export(fixture(fid), "xlsx")[0]))
        for ws in book.worksheets:
            assert str(ws.page_setup.paperSize) == "9", (fid, ws.title)  # A4
            assert ws.sheet_properties.pageSetUpPr.fitToPage, (fid, ws.title)
            assert str(ws.page_setup.fitToWidth) == "1" and str(ws.page_setup.fitToHeight) == "0", (fid, ws.title)
