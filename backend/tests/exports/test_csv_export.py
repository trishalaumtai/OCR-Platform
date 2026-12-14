"""CSV export over the synthetic fixtures: round trip with the csv module against ``fixture.tables``,
encoding, quoting, column counts, ZIP naming, formula guard and key information with tables."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.services.exports import export_filename
from app.services.exports.csv_export import csv_cell, rows_to_csv, slug

from .fixtures import INJECTION_CELLS, fixture
from .harness import csv_rows, export

BOM = b"\xef\xbb\xbf"


def files_of(data: bytes) -> dict[str, bytes]:
    if data[:2] != b"PK":
        return {"": data}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def guarded(text: str) -> str:
    """What the formula guard makes of a cell (documented convention: a leading apostrophe)."""
    return "'" + text if csv_cell(text).lstrip('"').startswith("'") else text


@pytest.mark.parametrize("fid", ["T03", "T05", "T06", "T07", "T17", "T19", "T20", "T24"])
def test_round_trip_matches_the_fixture_tables(fid):
    f = fixture(fid)
    data, _ = export(f, "csv")
    tables = [csv_rows(body) for name, body in files_of(data).items()]
    expected = [[[guarded(c) for c in row] for row in table] for table in f.tables]
    assert tables == expected


@pytest.mark.parametrize("fid", ["T03", "T05", "T06", "T07", "T13", "T14", "T24"])
def test_encoding_line_ends_and_column_counts(fid):
    data, _ = export(fixture(fid), "csv")
    for name, body in files_of(data).items():
        assert body.startswith(BOM), name
        text = body.decode("utf-8-sig")
        assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", "")
        rows = csv_rows(body)
        assert len({len(r) for r in rows}) == 1, name  # the same number of columns in every row


def test_merged_cells_keep_text_in_the_top_left_cell():
    rows = csv_rows(export(fixture("T05"), "csv")[0])
    assert rows[0] == ["Region", "Sales (units)", "", "Revenue (RM)", ""]
    assert rows[1] == ["", "2024", "2025", "2024", "2025"]
    assert rows[-1] == ["Total", "", "", "152,600.00", "171,500.00"]  # no invented or repeated values


def test_values_are_written_exactly():
    rows = csv_rows(export(fixture("T03"), "csv")[0])
    assert rows[0] == ["Item", "2025 (RM)", "2024 (RM)"]  # no title row before the header
    assert ["Cost of sales", "(742,118.25)", "(655,400.10)"] in rows and ["Other income", "12,500.00", "-"] in rows
    rows = csv_rows(export(fixture("T07"), "csv")[0])
    assert rows[1][:3] == ["01/01/2025", "JV-0001", "0012345"] and rows[4][2] == "1234567890123456"
    assert rows[1][4:6] == ["", ""]  # empty cells kept


def test_quoting_is_rfc4180():
    text = rows_to_csv([["a,b", 'say "hi"', "line\nbreak"], ["x"]])
    assert text == '"a,b","say ""hi""","line\nbreak"\r\nx,,'


def test_t24_formula_guard():
    rows = csv_rows(export(fixture("T24"), "csv")[0])
    values = {r[0]: r[1] for r in rows[1:]}
    assert values["Formula"] == "'" + INJECTION_CELLS[1][1]
    assert values["Plus"] == "'+SUM(A1:A9)" and values["Minus"] == "'-2+3" and values["At"].startswith("'@")
    assert values["Tab"] == "'=1+1" and values["Number"] == "-45.00"  # a real number is left alone


def test_t06_zip_names_carry_number_and_caption():
    f = fixture("T06")
    data, info = export(f, "csv")
    assert info.filename == "department-fact-sheet-ocr-tables.zip" and info.media_type == "application/zip"
    assert list(files_of(data)) == [
        "department-fact-sheet-ocr-table-1-staff-directory.csv",
        "department-fact-sheet-ocr-table-2-asset-register.csv",
        "department-fact-sheet-ocr-table-3-budget-versus-actual.csv",
    ]
    data, info = export(f, "csv", table=2)
    assert info.filename == "department-fact-sheet-ocr-table-2.csv" and csv_rows(data)[1][0] == "Laptop"


@pytest.mark.parametrize("fid, name", [("T13", "invoice-inv-2026-0107"), ("T14", "resit-restoran")])
def test_key_information_comes_with_the_tables(fid, name):
    f = fixture(fid)
    data, info = export(f, "csv")
    assert info.filename == f"{name}-ocr-key-information-and-tables.zip" == export_filename(f.job, "csv")
    files = files_of(data)
    assert f"{name}-ocr-key-information.csv" in files
    tables = [n for n in files if "-ocr-table-" in n]
    assert tables == [f"{name}-ocr-table-1.csv"]
    assert csv_rows(files[tables[0]]) == f.tables[0]
    assert csv_rows(files[f"{name}-ocr-key-information.csv"])[0][0] == "Field"


def test_t04_page_parts_stay_one_csv_each_with_their_header():
    f = fixture("T04")
    data, _ = export(f, "csv")
    files = files_of(data)
    assert len(files) == 3
    assert [csv_rows(b) for b in files.values()] == f.tables


def test_slug():
    assert slug("Budget versus actual (RM)") == "budget-versus-actual-rm"
    assert slug("Kafé «Seri»") == "kafe-seri"
    assert slug("会议") == ""
    assert len(slug("word " * 40)) <= 40
