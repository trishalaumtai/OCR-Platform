"""Server-side exports (app/services/exports): every format is written, re-opened with a real
reader and checked for content, structure and safety."""

from __future__ import annotations

import copy
import csv
import io
import json
import zipfile
from html.parser import HTMLParser
from pathlib import Path

import pytest
from PIL import Image

from app.services.exports import (
    BATCH_FORMATS,
    FORMATS,
    ExportSource,
    ExportUnavailable,
    availability,
    export_filename,
    needed_crops,
    table_count,
    write_export,
)
from app.services.exports.common import formula_to_readable, parse_latex_table, reviewed_result
from app.services.exports.csv_export import csv_cell
from app.services.exports.xlsx import parse_number

FIXTURES = Path(__file__).parent / "fakes" / "fixtures"
FIXTURE_NAMES = [
    "standard_text", "multi_page", "table", "formula", "pictures", "quality_warnings", "long_document", "empty",
]


# ── Builders ────────────────────────────────────────────────────────────────


def el(kind: str, text: str = "", bbox=(0.1, 0.1, 0.5, 0.2), **extra) -> dict:
    element = {
        "type": kind,
        "text": text,
        "bbox": dict(zip(("xmin", "ymin", "xmax", "ymax"), bbox)) if bbox else None,
        "description": "",
        "confidence": None,
        "image_url": None,
        "ocr_source": "nemotron-parse",
        "raw_type": None,
        "truncated": False,
    }
    element.update(extra)
    return element


def page(number: int, elements: list[dict], text_layer: bool = False) -> dict:
    return {"page_number": number, "text_layer_available": text_layer, "trimmed": None, "quality": "ok",
            "elements": elements}


def job_of(pages: list[dict], *, name="Laporan Jualan.pdf", fmt="pdf", corrections=None, goal="editable_copy"):
    return {
        "id": "job-0001",
        "owner": "owner-secret",
        "user_id": "user-secret",
        "status": "done",
        "goal": goal,
        "options": {},
        "result_job_id": "svc-job-secret",
        "corrections": corrections or {},
        "file": {"name": name, "content_type": "application/pdf", "detected_format": fmt, "size_bytes": 10,
                 "sha256": "0" * 64, "stored_as": "files/secret-stored-path.bin"},
        "result": {"document_name": name, "page_count": len(pages), "mode_used": "auto",
                   "job_id": "svc-job-secret", "pages": pages, "parser": "p", "parser_version": "1",
                   "warnings": ["page 0: something"]},
    }


def fixture_job(name: str, **kwargs) -> dict:
    result = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    job = job_of([], name=result["document_name"], **kwargs)
    job["result"] = result
    return job


def png(size=(40, 20), color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def export(job, fmt, *, crops=None, original=None, table=None):
    out = io.BytesIO()
    info = write_export(ExportSource(job=job, original_path=original, crops=crops or {}), fmt, out, table=table)
    return out.getvalue(), info


MERGED = r"""\begin{tabular}{|l|c|c|}
\hline
\multirow{2}{*}{Kawasan} & \multicolumn{2}{c}{Jualan} \\ \cline{2-3}
 & 2023 & 2024 \\
\hline
Utara & 1,234.50 & -3 \\
Selatan & 45\% & 2024-03-15 \\
\hline
\end{tabular}"""

INJECTION = r"""\begin{tabular}{lll}
ID & Formula & Note \\
00123 & =SUM(A1) & @cmd \\
0123456789 & -1+2 & <span>bold</span> \\
\end{tabular}"""

FORMULA = r"\(x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}\)"
PIC_URL = "/media/svc-job-secret/picture_0.png"
MISSING_URL = "/media/svc-job-secret/picture_1.png"


def rich_job(**kwargs) -> dict:
    return job_of(
        [
            page(0, [
                el("Title", "Laporan Jualan Tahunan"),
                el("Section-header", "Ringkasan Prestasi"),
                el("Text", "Jualan meningkat di Pulau Pinang."),  # corrected below
                el("Text", "Kafé «Seri» naïve — façade <span>not bold</span> & more"),
                el("Text", "Item pertama", raw_type="List-item"),
                el("Text", "Item kedua", raw_type="List-item"),
                el("Caption", "Jadual 1: Jualan mengikut kawasan"),
                el("Table", MERGED),
                el("Formula", FORMULA),
                el("Picture", "Paksi X", image_url=PIC_URL, description="Carta bar jualan bulanan"),
                el("Caption", "Rajah 1: Jualan bulanan"),
                el("Text", "Halaman 1", raw_type="Page-footer"),
            ]),
            page(1, [
                el("Section-header", "Lampiran"),
                el("Table", INJECTION),
                el("Picture", "", image_url=MISSING_URL, description=""),
            ]),
        ],
        corrections={"0:2": "Jualan meningkat di Kuala Terengganu."},
        **kwargs,
    )


CROPS = {PIC_URL: png((240, 120))}


# ── Shared behaviour ────────────────────────────────────────────────────────


def test_formats_and_contract_shape():
    assert FORMATS == ("docx", "pdf", "xlsx", "txt", "md", "csv", "json", "html", "tex", "images")
    assert BATCH_FORMATS == FORMATS
    job = rich_job()
    assert set(availability(job, original_available=True)) == set(BATCH_FORMATS)
    assert table_count(job) == 2
    assert needed_crops(job, "docx") == [PIC_URL, MISSING_URL]
    assert needed_crops(job, "html") == needed_crops(job, "images") == [PIC_URL, MISSING_URL]
    assert needed_crops(job, "txt") == []


def test_corrections_applied_without_mutating_the_job():
    job = rich_job()
    before = copy.deepcopy(job)
    for fmt in ("txt", "md", "html", "json"):
        data, _ = export(job, fmt, crops=CROPS)
        text = _md_from_zip(data) if fmt == "md" else data.decode("utf-8")  # md + crops: a ZIP
        assert "Kuala Terengganu" in text
        if fmt != "json":
            assert "Pulau Pinang" not in text
    assert job == before
    assert reviewed_result(job)["pages"][0]["elements"][2]["text"] == "Jualan meningkat di Kuala Terengganu."


def test_filenames():
    job = rich_job()
    assert export_filename(job, "docx") == "Laporan Jualan-ocr.docx"
    assert export_filename(job, "csv") == "Laporan Jualan-ocr-tables.zip"
    assert export_filename(job, "csv", table=2) == "Laporan Jualan-ocr-table-2.csv"
    assert export_filename(job_of([], name="../../evil<>.png"), "txt") == "_evil_-ocr.txt"
    assert export_filename(job_of([], name=".pdf"), "md") == "document-ocr.md"
    assert export_filename(job, "images") == "Laporan Jualan-ocr-images.zip"
    assert export_filename(job, "tex") == "Laporan Jualan-ocr-latex.zip"  # pictures: main.tex + images/
    assert export_filename(job_of([page(0, [el("Text", "x")])]), "tex") == "Laporan Jualan-ocr.tex"
    with pytest.raises(ValueError):
        export_filename(job, "exe")


def test_formula_and_table_helpers():
    assert formula_to_readable(FORMULA) == "x = (−b ± √(b² − 4ac)) / (2a)"
    assert formula_to_readable(r"\(\sum_{i=1}^{n} x_i \leq \alpha\)") == "∑ᵢ₌₁ⁿ xᵢ ≤ α"
    assert formula_to_readable(r"\(\unknown{x} + 1\)") == r"\unknown{x} + 1"
    parsed = parse_latex_table(MERGED)
    assert parsed.rows == [["Kawasan", "Jualan", ""], ["", "2023", "2024"], ["Utara", "1,234.50", "-3"],
                           ["Selatan", "45%", "2024-03-15"]]
    assert sorted(parsed.merges) == [(0, 0, 1, 0), (0, 1, 0, 2)]
    assert parsed.header_rows() == 2
    assert parse_latex_table(r"\begin{tabular}{ll} Day & mm \\ Mon & 4") .rows == [["Day", "mm"], ["Mon", "4"]]
    assert parse_latex_table("just text") is None
    assert parse_latex_table(r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}") is None


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_every_available_format_exports_each_fixture(name, tmp_path):
    original = tmp_path / "original.png"
    original.write_bytes(png((300, 400), (255, 255, 255)))
    job = fixture_job(name, fmt="png")
    crops = {url: png() for url in needed_crops(job, "html")}
    reasons = availability(job, original_available=True)
    for fmt in BATCH_FORMATS:
        if reasons[fmt] is None:
            data, info = export(job, fmt, crops=crops, original=original)
            assert data, fmt
            assert info.filename.startswith(Path(job["file"]["name"]).stem)
        else:
            with pytest.raises(ExportUnavailable) as caught:
                export(job, fmt, crops=crops, original=original)
            assert caught.value.reason == reasons[fmt]


# ── Availability ────────────────────────────────────────────────────────────


def test_availability_reasons():
    job = rich_job()
    assert availability(job, original_available=True) == {f: None for f in BATCH_FORMATS}
    assert availability(job, original_available=False)["pdf"] == "original_missing"
    assert availability(rich_job(fmt="gif"), original_available=True)["pdf"] == "unsupported_source"

    text_only = job_of([page(0, [el("Text", "Hello", bbox=None)])])
    reasons = availability(text_only, original_available=True)
    assert reasons["pdf"] == "no_positions"
    assert reasons["xlsx"] == reasons["csv"] == "no_tables"
    assert reasons["images"] == "no_images"
    assert reasons["txt"] is None and reasons["json"] is None

    empty = job_of([page(0, [])])
    reasons = availability(empty, original_available=True)
    assert reasons["txt"] == reasons["md"] == reasons["docx"] == reasons["html"] == "no_text"
    assert reasons["tex"] == "no_text"
    assert reasons["images"] == "no_images"
    assert reasons["pdf"] == "no_text"
    assert reasons["json"] is None

    # A PDF that already has its own text layer stays exportable (its pages are kept as they are).
    layered = job_of([page(0, [el("Text", "x", bbox=None)], text_layer=True)])
    assert availability(layered, original_available=True)["pdf"] is None


def test_unavailable_exports_raise():
    job = job_of([page(0, [el("Text", "Hello")])])
    for fmt, reason in (("xlsx", "no_tables"), ("csv", "no_tables"), ("images", "no_images")):
        with pytest.raises(ExportUnavailable) as caught:
            export(job, fmt)
        assert caught.value.reason == reason
    with pytest.raises(ExportUnavailable) as caught:
        export(job, "pdf", original=None)
    assert caught.value.reason == "original_missing"
    with pytest.raises(ExportUnavailable) as caught:
        export(rich_job(), "csv", table=3)
    assert caught.value.reason == "table_not_found"
    # Pictures exist but no crop could be fetched.
    with pytest.raises(ExportUnavailable) as caught:
        export(rich_job(), "images", crops={})
    assert caught.value.reason == "no_images"


# ── txt / md ────────────────────────────────────────────────────────────────


def test_plain_text():
    data, info = export(rich_job(), "txt")
    assert info.media_type.startswith("text/plain")
    text = data.decode("utf-8")
    assert not text.startswith("﻿")
    assert text.startswith("--- Page 1 of 2 ---\n\nLaporan Jualan Tahunan\n\nRingkasan Prestasi\n\nJualan meningkat di Kuala Terengganu.\n\n")
    assert "Kafé «Seri» naïve — façade <span>not bold</span> & more" in text
    assert "Utara\t1,234.50\t-3" in text
    assert "Kawasan\tJualan\t" in text
    assert "x = (−b ± √(b² − 4ac)) / (2a)" in text
    assert "Carta bar" not in text  # generated descriptions are not document text
    assert text.endswith("\n") and "\n\n\n" not in text
    assert text.index("Halaman 1") < text.index("Lampiran")  # page order


def _md_from_zip(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(next(n for n in archive.namelist() if n.endswith(".md"))).decode("utf-8")


def test_markdown():
    data, info = export(rich_job(), "md", crops=CROPS)
    assert info.filename == "Laporan Jualan-ocr-md.zip"  # pictures with crops: .md + images/
    text = _md_from_zip(data)
    assert "# Laporan Jualan Tahunan" in text
    assert "## Ringkasan Prestasi" in text
    assert "- Item pertama\n- Item kedua" in text  # one tight list (was one paragraph per item)
    assert "$x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}$" in text  # \( \) formula: inline maths (was $$)
    # merged cells: a plain pipe table, the stacked headers joined (raw HTML tables are hidden by
    # many Markdown viewers)
    assert "| Kawasan | Jualan 2023 | Jualan 2024 |\n| --- | --- | --- |\n| Utara |" in text
    assert "<table" not in text
    assert "![Rajah 1: Jualan bulanan](images/page_001_figure_001.png)" in text
    assert "| ID | Formula | Note |\n| --- | --- | --- |\n| 00123 | =SUM(A1) | @cmd |" in text
    assert "> **Image description (generated):** Carta bar jualan bulanan" in text
    assert "> **Text in the image:** Paksi X" in text
    assert "\n\n---\n\n## Lampiran" in text
    pipes = job_of([page(0, [el("Table", r"\begin{tabular}{ll} a|b & c \\ \end{tabular}")])])
    assert "| a\\|b | c |" in export(pipes, "md")[0].decode()


# ── csv ─────────────────────────────────────────────────────────────────────


def test_csv_cell_guard():
    assert csv_cell("plain") == "plain"
    assert csv_cell("a,b") == '"a,b"'
    assert csv_cell('say "hi"') == '"say ""hi"""'
    assert csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert csv_cell("@cmd") == "'@cmd"
    assert csv_cell("-1+2") == "'-1+2"
    assert csv_cell("-5") == "-5"
    assert csv_cell("-12%") == "-12%"


def _read_csv(data: bytes) -> list[list[str]]:
    assert data.startswith(b"\xef\xbb\xbf")
    text = data.decode("utf-8-sig")
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")
    return list(csv.reader(io.StringIO(text, newline="")))


def test_csv_single_table_and_zip_of_tables():
    job = rich_job()
    data, info = export(job, "csv", table=2)
    assert info.filename == "Laporan Jualan-ocr-table-2.csv" and info.media_type.startswith("text/csv")
    rows = _read_csv(data)
    assert rows == [["ID", "Formula", "Note"], ["00123", "'=SUM(A1)", "'@cmd"],
                    ["0123456789", "'-1+2", "<span>bold</span>"]]

    data, info = export(job, "csv")
    assert info.media_type == "application/zip" and info.filename == "Laporan Jualan-ocr-tables.zip"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        # Members are named with the table's number and title (caption, else the heading before it).
        assert archive.namelist() == ["Laporan Jualan-ocr-table-1-jualan-mengikut-kawasan.csv",
                                      "Laporan Jualan-ocr-table-2-lampiran.csv"]
        first = _read_csv(archive.read("Laporan Jualan-ocr-table-1-jualan-mengikut-kawasan.csv"))
    assert first[0] == ["Kawasan", "Jualan", ""]
    assert first[2] == ["Utara", "1,234.50", "-3"]

    single = fixture_job("table")
    data, info = export(single, "csv")
    assert info.filename == "sample-table-ocr.csv"
    assert _read_csv(data)[1] == ["Notebook", "12", "2.50"]


# ── json ────────────────────────────────────────────────────────────────────


def test_json():
    data, info = export(rich_job(), "json")
    assert info.media_type == "application/json"
    raw = data.decode("utf-8")
    doc = json.loads(raw)
    assert doc["schema_version"] == "3.0" and doc["schema"]
    assert doc["document"] == "Laporan Jualan.pdf" and doc["document_info"]["goal"] == "editable_copy"
    assert doc["exported_at"].endswith("Z")
    assert doc["corrected"] is True
    assert doc["corrections"] == [{"page": 1, "element": 2, "type": "Text",
                                   "original": "Jualan meningkat di Pulau Pinang.",
                                   "corrected": "Jualan meningkat di Kuala Terengganu."}]
    elements = doc["result"]["pages"][0]["elements"]
    # The OCR's text and the correction are kept apart (schema 3.0).
    assert elements[2]["text"] == "Jualan meningkat di Pulau Pinang."
    assert elements[2]["corrected_text"] == elements[2]["final_text"] == "Jualan meningkat di Kuala Terengganu."
    assert elements[7]["text"] == MERGED and elements[7]["bbox"]["xmin"] == 0.1
    assert elements[9]["image"] == "page_001_figure_001.png" and "image_url" not in elements[9]
    assert doc["result"]["warnings"] == ["page 0: something"]
    assert doc["result"]["pages"][0]["quality"] == "ok"
    for secret in ("owner-secret", "user-secret", "stored_as", "secret-stored-path", "svc-job-secret", "/media/"):
        assert secret not in raw
    assert "Kafé «Seri»" in raw  # not \u-escaped


# ── html ────────────────────────────────────────────────────────────────────


class _Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


def test_html():
    data, info = export(rich_job(), "html", crops=CROPS)
    assert info.media_type.startswith("text/html")
    html = data.decode("utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert "<script" not in html.lower()
    assert "&lt;span&gt;not bold&lt;/span&gt; &amp; more" in html and "<span>" not in html
    parser = _Collector()
    parser.feed(html)
    tags = parser.tags
    names = [t for t, _ in tags]
    assert ("html", {"lang": "und"}) in tags
    assert ("meta", {"charset": "utf-8"}) in tags
    csp = [a["content"] for t, a in tags if t == "meta" and a.get("http-equiv") == "Content-Security-Policy"]
    assert csp == ["default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"]
    # The first element (a Title) is the report's single <h1>; the file name is shown below it.
    assert names.count("section") == 2 and names.count("h1") == 1
    assert "ul" in names and names.count("li") == 2 + 4 + 1  # list items, contents links, one processing note
    text = "".join(parser.text)
    assert "Page 1 of 2" in text and "Page 2 of 2" in text
    assert "Laporan Jualan Tahunan" in text and "Kuala Terengganu" in text
    # Tables: caption, header cells with scope, merged cells.
    assert names.count("table") == 2 and names.count("caption") == 2
    assert "Jadual 1: Jualan mengikut kawasan" in text and "Table 2" in text
    ths = [a for t, a in tags if t == "th"]
    assert all(a.get("scope") in ("col", "colgroup") for a in ths)
    assert {"scope": "col", "rowspan": "2"} in ths and {"scope": "colgroup", "colspan": "2"} in ths
    assert "=SUM(A1)" in text
    # Formula: MathML with the readable text as alttext, and the LaTeX in <details>.
    maths = [a for t, a in tags if t == "math"]
    assert maths == [{"xmlns": "http://www.w3.org/1998/Math/MathML", "display": "block", "role": "math",
                      "alttext": "x = (−b ± √(b² − 4ac)) / (2a)"}]
    assert "mfrac" in names and "msqrt" in names and "details" in names
    # Pictures: embedded PNG with the description as alt; generated description labelled.
    imgs = [a for t, a in tags if t == "img"]
    assert len(imgs) == 1
    assert imgs[0]["src"].startswith("data:image/png;base64,") and imgs[0]["alt"] == "Carta bar jualan bulanan"
    assert names.count("figure") == 2 and "figcaption" in names
    assert "Image description (generated):" in text and "Rajah 1: Jualan bulanan" in text
    assert "image unavailable" in text
    assert "/media/" not in html


# ── xlsx ────────────────────────────────────────────────────────────────────


def test_parse_number():
    assert parse_number("1,234.50") == (1234.5, "#,##0.00")
    assert parse_number("-3") == (-3, "0")
    assert parse_number("45%") == (0.45, "0%")
    assert parse_number("0.5") == (0.5, "0.0")
    for text in ("00123", "0123456789", "60123456789", "12a", "RM5", "-1+2", "1,23", "+5", "1.2.3", ""):
        assert parse_number(text) is None, text


def test_xlsx():
    from openpyxl import load_workbook

    data, info = export(rich_job(), "xlsx")
    assert info.filename == "Laporan Jualan-ocr.xlsx"
    wb = load_workbook(io.BytesIO(data))
    # Sheets are named after the caption / the heading before the table; two tables: no Contents sheet.
    assert wb.sheetnames == ["T1 p1 Jualan mengikut kawasan", "T2 p2 Lampiran"]

    merged = wb["T1 p1 Jualan mengikut kawasan"]
    assert merged["A1"].value == "Jadual 1: Jualan mengikut kawasan"  # title row
    assert {str(r) for r in merged.merged_cells.ranges} == {"A2:A3", "B2:C2"}
    assert merged.freeze_panes == "A4"
    assert merged["A2"].value == "Kawasan" and merged["A2"].font.b
    assert merged["B3"].value == "2023" and merged["B3"].data_type == "s"  # header stays text
    assert merged["B4"].value == 1234.5 and merged["B4"].number_format == "#,##0.00"
    assert merged["C4"].value == -3
    assert merged["B5"].value == 0.45 and merged["B5"].number_format == "0%"
    assert merged["C5"].is_date and merged["C5"].value.date().isoformat() == "2024-03-15"

    injection = wb["T2 p2 Lampiran"]
    assert injection.freeze_panes == "A3"
    assert injection["A3"].value == "00123" and injection["A3"].data_type == "s"
    assert injection["A4"].value == "0123456789" and injection["A4"].data_type == "s"
    assert injection["B3"].value == "=SUM(A1)" and injection["B3"].data_type == "s"
    assert injection["C3"].value == "@cmd" and injection["B4"].value == "-1+2"
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (ws.title, cell.coordinate)
    # The raw XML has no formula element at all.
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            if name.startswith("xl/worksheets/"):
                assert b"<f>" not in archive.read(name) and b"<f " not in archive.read(name)


def test_xlsx_unparseable_table_gets_its_own_sheet():
    from openpyxl import load_workbook

    job = job_of([page(0, [el("Table", r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}")])])
    wb = load_workbook(io.BytesIO(export(job, "xlsx")[0]))
    assert wb.sheetnames == ["T1 p1"]
    assert "minipage" in wb["T1 p1"]["A2"].value


# ── docx ────────────────────────────────────────────────────────────────────


def test_docx():
    from docx import Document

    data, info = export(rich_job(), "docx", crops=CROPS)
    assert info.media_type.endswith("wordprocessingml.document")
    doc = Document(io.BytesIO(data))
    paragraphs = [(p.style.name, p.text) for p in doc.paragraphs]
    assert ("Title", "Laporan Jualan Tahunan") in paragraphs
    assert ("Heading 2", "Ringkasan Prestasi") in paragraphs
    assert ("Heading 2", "Lampiran") in paragraphs
    assert ("List Bullet", "Item pertama") in paragraphs
    texts = [t for _, t in paragraphs]
    assert "Jualan meningkat di Kuala Terengganu." in texts and "Pulau Pinang" not in " ".join(texts)
    assert "Kafé «Seri» naïve — façade <span>not bold</span> & more" in texts
    # The formula is an editable Word equation (OMML), centred, followed by its exact LaTeX source.
    m = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
    formula = next(p for p in doc.paragraphs if p._p.find(f"{m}oMathPara") is not None)
    assert formula.alignment == 1  # centred
    assert any(t.text == "±" for t in formula._p.iter(f"{m}t")) and formula._p.find(f".//{m}rad") is not None
    assert f"LaTeX source: {FORMULA}" in texts
    footer = next(p for p in doc.paragraphs if p.text == "Page footer: Halaman 1")
    assert footer.style.font.size.pt == 8
    assert "Image description (generated): Carta bar jualan bulanan" in texts
    assert any("image unavailable" in t for t in texts)

    assert len(doc.tables) == 2
    first = doc.tables[0]
    assert first.cell(0, 0).text == "Kawasan" and first.cell(1, 0)._tc is first.cell(0, 0)._tc  # merged down
    assert first.cell(0, 1)._tc is first.cell(0, 2)._tc and first.cell(0, 1).text == "Jualan"  # merged across
    assert first.cell(2, 1).text == "1,234.50"
    assert first.rows[0]._tr.trPr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tblHeader") is not None
    assert doc.tables[1].cell(1, 1).text == "=SUM(A1)"

    shapes = doc.inline_shapes
    assert len(shapes) == 1
    assert shapes[0]._inline.docPr.get("descr") == "Carta bar jualan bulanan"
    assert shapes[0].width.inches == pytest.approx(240 / 96, abs=0.01)
    # The text flows: OCR pages are not forced onto new Word pages.
    xml = doc.element.body.xml
    assert xml.count('w:type="page"') == 0


def test_docx_wide_picture_is_scaled():
    from docx import Document

    job = job_of([page(0, [el("Picture", image_url=PIC_URL, description="")])])
    data, _ = export(job, "docx", crops={PIC_URL: png((1200, 300))})
    shape = Document(io.BytesIO(data)).inline_shapes[0]
    assert shape.width.inches == pytest.approx((210 / 25.4) - 1.5, abs=0.01)  # the A4 text width
    assert shape.height.inches == pytest.approx(shape.width.inches / 4, abs=0.01)  # aspect ratio kept
    assert shape._inline.docPr.get("descr") == "Image 1 from page 1"


# ── images ──────────────────────────────────────────────────────────────────


def test_images_zip():
    data, info = export(rich_job(), "images", crops=CROPS)
    assert info.media_type == "application/zip"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == ["Extracted_Images/page_001_figure_001.png", "manifest.json", "descriptions.txt"]
        assert archive.read("Extracted_Images/page_001_figure_001.png") == CROPS[PIC_URL]
        notes = archive.read("descriptions.txt").decode("utf-8")
    assert "Image description (generated): Carta bar jualan bulanan" in notes
    assert "Caption: Rajah 1: Jualan bulanan" in notes
    assert "page_002_figure_001 (image unavailable)" in notes


def test_table_numbering_counts_every_table_and_skips_non_grids_in_csv():
    simple = r"\begin{tabular}{ll} a & b \\ c & d \end{tabular}"
    broken = r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}"
    job = job_of([page(0, [el("Table", simple), el("Table", broken)]), page(1, [el("Table", simple)])])
    assert table_count(job) == 3
    assert availability(job, original_available=False)["csv"] is None
    data, info = export(job, "csv")
    assert info.filename == "Laporan Jualan-ocr-tables.zip"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == ["Laporan Jualan-ocr-table-1.csv", "Laporan Jualan-ocr-table-3.csv"]  # no titles
    with pytest.raises(ExportUnavailable) as caught:
        export(job, "csv", table=2)
    assert caught.value.reason == "no_tables"
    assert _read_csv(export(job, "csv", table=3)[0]) == [["a", "b"], ["c", "d"]]
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(export(job, "xlsx")[0]))
    # Three table sheets (never combined: table 1 is not the last thing on its page), so Contents first.
    assert wb.sheetnames == ["Contents", "T1 p1", "T2 p1", "T3 p2"]
    # Only a non-grid table: CSV unavailable, xlsx still shows its source.
    only_broken = job_of([page(0, [el("Table", broken)])])
    reasons = availability(only_broken, original_available=False)
    assert reasons["csv"] == "no_tables" and reasons["xlsx"] is None


def test_zip_worker_csv_leaves_out_non_grid_tables(tmp_path):
    """A document with a readable and an unreadable table: the readable one goes in the batch ZIP
    under its own number, and the document still counts as exported."""
    from app.services.export_worker import ROOT, ExportWorker
    from app.storage.export_files import ExportFiles

    simple = r"\begin{tabular}{ll} a & b \\ c & d \end{tabular}"
    broken = r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}"
    job = job_of([page(0, [el("Table", broken), el("Table", simple)])])
    worker = ExportWorker(None, None, None, ExportFiles(tmp_path), None)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        first = worker._write_entries(archive, ExportSource(job=job), "csv", "report")
    assert first == "report-table-2.csv"
    with zipfile.ZipFile(buffer) as archive:
        assert archive.namelist() == [f"{ROOT}/report-table-2.csv"]
