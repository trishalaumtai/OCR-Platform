"""Labels the exporters add themselves follow the export's language (English or Malay)."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.services.exports import LANGUAGES, ExportSource, write_export
from app.services.exports.common import LABELS, Labels

from .test_exports import CROPS, _Collector, rich_job


def export(fmt, language=None):
    out = io.BytesIO()
    kwargs = {} if language is None else {"language": language}
    write_export(ExportSource(job=rich_job(), original_path=None, crops=CROPS, **kwargs), fmt, out)
    return out.getvalue()


def test_label_tables_match():
    assert LANGUAGES == ("en", "ms")
    assert LABELS["en"].keys() == LABELS["ms"].keys()
    assert Labels("fr").lang == Labels(None).lang == "en"


def _docx_texts(data):
    from docx import Document

    doc = Document(io.BytesIO(data))
    alts = [s._inline.docPr.get("title") for s in doc.inline_shapes]
    return [p.text for p in doc.paragraphs], alts, doc


def test_docx_labels():
    texts, alts, _ = _docx_texts(export("docx"))
    assert "Image description (generated): Carta bar jualan bulanan" in texts
    assert "Text in the image: Paksi X" in texts
    assert "Image 2 (page 2): image unavailable." in texts and alts == ["Image 1"]

    texts, alts, doc = _docx_texts(export("docx", "ms"))
    assert "Huraian imej (dijana): Carta bar jualan bulanan" in texts
    assert "Teks dalam imej: Paksi X" in texts
    assert "Imej 2 (halaman 2): imej tidak tersedia." in texts and alts == ["Imej 1"]
    assert not any("Image" in t for t in texts)
    assert doc.core_properties.language == "ms"


def test_docx_alt_text_without_description_is_translated():
    from docx import Document

    from .test_exports import PIC_URL, el, job_of, page, png

    job = job_of([page(0, [el("Picture", image_url=PIC_URL)])])
    out = io.BytesIO()
    write_export(ExportSource(job=job, crops={PIC_URL: png()}, language="ms"), "docx", out)
    shape = Document(io.BytesIO(out.getvalue())).inline_shapes[0]
    assert shape._inline.docPr.get("descr") == "Imej 1 dari halaman 1"


def test_html_labels():
    english = export("html").decode()
    assert "Page 1 of 2" in english and "Table 2" in english and "Image description (generated):" in english
    assert 'lang="en"' in english and 'lang="ms"' not in english

    malay = export("html", "ms").decode()
    parser = _Collector()
    parser.feed(malay)
    text = "".join(parser.text)
    for label in ("Halaman 1 daripada 2", "Jadual 2", "Huraian imej (dijana):", "Teks dalam imej:",
                  "Imej 2 (halaman 2): imej tidak tersedia.", "Sumber LaTeX", "Teks dikenal pasti daripada:"):
        assert label in text, label
    for label in ("Page 1", "Table 2", "Image description", "Text in the image", "image unavailable"):
        assert label not in text, label
    assert ("html", {"lang": "und"}) in parser.tags  # the document's own language is not guessed
    headings = [a for t, a in parser.tags if t == "h2" and a.get("class") == "page-heading"]
    assert headings and all(a.get("lang") == "ms" for a in headings)
    # The document's own caption is not marked as Malay; the generated "Jadual 2" is.
    captions = [a for t, a in parser.tags if t == "caption"]
    assert captions[0].get("lang") is None and captions[1].get("lang") == "ms"


def test_html_unreadable_table_note():
    from .test_exports import el, job_of, page

    job = job_of([page(0, [el("Table", r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}")])])
    out = io.BytesIO()
    write_export(ExportSource(job=job, language="ms"), "html", out)
    assert "Jadual 1 (jadual ini tidak dapat dibaca sebagai grid; teks sumbernya dipaparkan)" in out.getvalue().decode()


def test_markdown_labels():
    def md(language=None):  # with crops the Markdown export is a ZIP (.md + images/)
        with zipfile.ZipFile(io.BytesIO(export("md", language))) as archive:
            return archive.read("Laporan Jualan-ocr.md").decode()

    english = md()
    assert "**Image description (generated):** Carta" in english and "**Text in the image:** Paksi X" in english
    malay = md("ms")
    assert "> **Huraian imej (dijana):** Carta bar jualan bulanan" in malay
    assert "> **Teks dalam imej:** Paksi X" in malay
    assert "Image" not in malay


def test_images_labels():
    def notes(language=None):
        with zipfile.ZipFile(io.BytesIO(export("images", language))) as archive:
            return archive.read("descriptions.txt").decode()

    english = notes()
    assert "Caption: Rajah 1" in english and "(image unavailable)" in english
    malay = notes("ms")
    for label in ("Kapsyen: Rajah 1: Jualan bulanan", "Huraian imej (dijana): Carta bar jualan bulanan",
                  "Teks dalam imej: Paksi X", "page_002_figure_001 (imej tidak tersedia)"):
        assert label in malay, label
    assert "Caption" not in malay and "Image" not in malay


def test_xlsx_labels():
    from openpyxl import load_workbook

    from .test_exports import el, job_of, page

    # Sheets are named after the tables' captions / headings (the document's own words).
    wb = load_workbook(io.BytesIO(export("xlsx")))
    assert wb.sheetnames == ["T1 p1 Jualan mengikut kawasan", "T2 p2 Lampiran"]
    assert wb["T1 p1 Jualan mengikut kawasan"]["A2"].value == "Kawasan"  # below the title row

    # Without a caption or heading: "Table N" / "Jadual N"; three tables or more: a Contents sheet.
    simple = r"\begin{tabular}{ll} a & b \\ c & d \end{tabular}"
    job = job_of([page(0, [el("Table", simple), el("Table", simple), el("Text", "x"), el("Table", simple)])])
    out = io.BytesIO()
    write_export(ExportSource(job=job, language="ms"), "xlsx", out)
    wb = load_workbook(io.BytesIO(out.getvalue()))
    assert wb.sheetnames == ["Kandungan", "T1 p1", "T2 p1", "T3 p1"]
    rows = [[c.value for c in row] for row in wb["Kandungan"].iter_rows()]
    assert rows[0][0] == "Laporan Jualan.pdf"
    assert [r[0] for r in rows[1:3]] == ["Halaman", "Jadual"]
    assert rows[1][1] == 1 and rows[2][1] == 3  # page and table counts stay numbers
    assert ["Helaian", "Jadual", "Halaman", "Baris", "Lajur", "Kapsyen"] in [r[:6] for r in rows]
    assert ["T2 p1", 2, 1, 2, 2, None] in [r[:6] for r in rows]


def test_xlsx_not_grid_note_and_long_unique_sheet_names():
    from openpyxl import load_workbook

    from app.services.exports.common import FoundTable
    from app.services.exports.xlsx import sheet_names

    from .test_exports import el, job_of, page

    job = job_of([page(0, [el("Table", r"\begin{tabular}{l}\begin{minipage}x\end{minipage}\end{tabular}")])])
    out = io.BytesIO()
    write_export(ExportSource(job=job, language="ms"), "xlsx", out)
    wb = load_workbook(io.BytesIO(out.getvalue()))
    assert wb["T1 p1"]["A1"].value == "Jadual ini tidak dapat dibaca sebagai grid. Teks sumbernya ada di bawah."
    big = [FoundTable(number=10**25, page=10**6, caption=None, parsed=None, latex="x") for _ in range(3)]
    names = sheet_names(big, Labels("ms"))
    assert all(len(n) <= 31 for n in names) and len({n.lower() for n in names}) == 3


@pytest.mark.parametrize("language", ["fr", "", None, "EN", "ms-MY"])
def test_unknown_language_falls_back_to_english(language):
    assert export("html", language) == export("html", "en")
    assert export("md", language) == export("md", "en")
    with zipfile.ZipFile(io.BytesIO(export("images", language))) as archive:
        assert "Image description (generated)" in archive.read("descriptions.txt").decode()
    from openpyxl import load_workbook

    assert load_workbook(io.BytesIO(export("xlsx", language))).sheetnames == ["T1 p1 Jualan mengikut kawasan", "T2 p2 Lampiran"]
    texts, alts, _ = _docx_texts(export("docx", language))
    assert "Text in the image: Paksi X" in texts and alts == ["Image 1"]
