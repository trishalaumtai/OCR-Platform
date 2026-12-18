"""Plain text (.txt) over the T01–T24 fixtures: UTF-8, reading order, tidy whitespace, every
table kept as tab-separated rows, corrections in, page separators between pages."""

from __future__ import annotations

import re
import time

import pytest

from app.services.exports import ExportUnavailable, availability

from .fixtures import MERGED_ROWS, PRIVATE, Fixture, all_fixtures, el, fixture, job_of, page
from .harness import export

FIXTURES = {f.id: f for f in all_fixtures()}
WITH_TEXT = [fid for fid, f in FIXTURES.items() if fid != "T21"]


def txt(f: Fixture, language="en") -> str:
    data, info = export(f, "txt", language=language)
    assert info.media_type == "text/plain; charset=utf-8" and info.filename.endswith("-ocr.txt")
    assert not data.startswith(b"\xef\xbb\xbf"), "no byte-order mark"
    return data.decode("utf-8")  # strict: the file is valid UTF-8


@pytest.mark.parametrize("fid", WITH_TEXT)
def test_content_and_whitespace(fid):
    f = FIXTURES[fid]
    text = txt(f)
    assert [t for t in f.text if t not in text] == []  # exact, not just whitespace-insensitive
    assert [t for t in f.absent if t in text] == []
    assert [p for p in PRIVATE if p in text] == []
    assert "/media/" not in text  # no picture URLs
    assert "\r" not in text and text.endswith("\n") and not text.endswith("\n\n")
    assert "\n\n\n" not in text, "never two empty lines in a row"
    assert not text.startswith(("\n", " "))
    assert not re.search(r"[ \t]+\n", re.sub(r"^.*\t.*$", "", text, flags=re.MULTILINE)), "trailing spaces"
    positions = [text.find(h) for h in f.headings]
    assert positions == sorted(positions) and -1 not in positions, "headings out of reading order"


@pytest.mark.parametrize("fid", [fid for fid, f in FIXTURES.items() if f.tables and f.check_tables])
def test_every_table_is_kept_as_tab_separated_rows(fid):
    text = txt(FIXTURES[fid])
    for table in FIXTURES[fid].tables:
        for row in table:
            assert "\t".join(row) in text.split("\n"), row


def test_merged_cells_keep_columns_aligned():
    lines = txt(FIXTURES["T05"]).split("\n")
    assert "Region\tSales (units)\t\tRevenue (RM)\t" in lines  # a merged cell: text in its first cell
    assert "\t2024\t2025\t2024\t2025" in lines
    rows = [line for line in lines if "\t" in line]
    assert len(rows) == len(MERGED_ROWS) and {line.count("\t") for line in rows} == {4}


def test_large_document_keeps_every_table_and_is_fast():
    f = FIXTURES["T22"]
    started = time.perf_counter()
    data, _ = export(f, "txt")
    elapsed = time.perf_counter() - started
    print(f"\n[measure] txt, T22 (50 pages): {elapsed * 1000:.1f} ms, {len(data) / 1024:.1f} KiB")
    text = data.decode("utf-8")
    assert sum(1 for line in text.split("\n") if line.startswith("Visitors\t")) == 10
    assert text.count("--- Page ") == 50  # every page, the first included (finding 2.5)
    assert elapsed < 2


def test_page_markers_on_every_page():
    text = txt(FIXTURES["T02"])
    assert text.startswith("--- Page 1 of 4 ---\n\n")  # page 1 too (finding 2.5)
    assert [m for m in re.findall(r"^--- (.*) ---$", text, re.MULTILINE)] == [
        "Page 1 of 4", "Page 2 of 4", "Page 3 of 4", "Page 4 of 4"]
    assert "\n\n--- Page 2 of 4 ---\n\n2. Section Method\n" in text
    assert "--- Halaman 2 daripada 4 ---" in txt(FIXTURES["T02"], language="ms")
    assert "---" not in txt(FIXTURES["T01"])  # one page: no separator
    # Page footers stay where the OCR found them (end of each page), as their own block.
    assert "\n\nAnnual Survey Report 2025 · page 1\n\n--- Page 2 of 4 ---" in text


def test_empty_pages_get_no_marker():
    job = job_of([page(0, [el("Text", "First page.")]), page(1, []), page(2, [el("Text", "Third page.")])],
                 name="gaps.pdf")
    assert txt(Fixture("G", "gaps", job)) == (
        "--- Page 1 of 3 ---\n\nFirst page.\n\n--- Page 3 of 3 ---\n\nThird page.\n")
    job = job_of([page(0, []), page(1, [el("Text", "Only the second page.")])], name="late.pdf")
    assert txt(Fixture("L", "late", job)).startswith("--- Page 2 of 2 ---\n\nOnly the second page.")


def test_line_breaks_and_paragraphs():
    job = job_of([page(0, [
        el("Text", "No. 12, Jalan Melati 3   \n43000 Kajang\n\n\n\nSelangor  "),
        el("Text", "Second paragraph, with punctuation: (a) “quotes”; 50% — done!"),
        el("Text", "   "),  # nothing: no empty block
        el("Text", "Third.\r\nLine two."),
    ])], name="address.pdf")
    assert txt(Fixture("A", "address", job)) == (
        "No. 12, Jalan Melati 3\n43000 Kajang\n\nSelangor\n\n"
        "Second paragraph, with punctuation: (a) “quotes”; 50% — done!\n\n"
        "Third.\nLine two.\n"
    )


def test_lists_formulas_and_pictures():
    text = txt(FIXTURES["T09"])
    assert "\n\n- Key terms\n- evaporation\n- condensation\n" in text  # one block, one item per line
    assert "A diagram showing" not in text  # generated descriptions are not document text
    job = job_of([page(0, [
        el("Text", "• Already bulleted", raw_type="list-item"),
        el("Text", "2. Numbered", raw_type="list-item"),
        el("Text", "After the list."),
        el("Picture", "Axis label inside the chart", image_url="/media/x/picture_0.png", description="A chart."),
    ])], name="list.pdf")
    assert txt(Fixture("L", "list", job)) == (
        "• Already bulleted\n2. Numbered\n\nAfter the list.\n\nAxis label inside the chart\n")
    maths = txt(FIXTURES["T08"])
    assert "x = (−b ± √(b² − 4ac)) / (2a)" in maths and "\\frac" not in maths


def test_unicode_and_symbols():
    text = txt(FIXTURES["T18"])
    for expected in ("会议地点：多功能厅", "இடம்: பல்நோக்கு மண்டபம்", "24 °C ± 2 °C", "120 m²", "≥ 3:1",
                     "résumé, naïve, Zürich"):
        assert expected in text
    assert "“simple, fresh, local”" in txt(FIXTURES["T16"])


def test_corrections_are_used():
    text = txt(FIXTURES["T20"])
    assert text.startswith("Meeting Minutes\n\nAttendees: Aisha, Ben, Chong\n\n")
    assert "Book venue\tChong" in text and "Book venue\tBen" not in text and "Minuts" not in text


def test_unreadable_table_falls_back_to_its_source():
    job = job_of([page(0, [el("Table", r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}")])],
                 name="odd.pdf")
    assert "\\begin{minipage}x\\end{minipage}" in txt(Fixture("O", "odd", job))


def test_empty_document_is_refused():
    f = FIXTURES["T21"]
    assert availability(f.job, original_available=False)["txt"] == "no_text"
    with pytest.raises(ExportUnavailable) as caught:
        export(f, "txt")
    assert caught.value.reason == "no_text"


def test_injection_text_is_written_as_is():
    text = txt(fixture("T24"))  # plain text cannot execute anything: no escaping, nothing lost
    assert "<img src=x onerror=alert(1)>" in text and "[click](javascript:alert(3))" in text
