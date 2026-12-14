"""Key information in the exports (job["fields"] + job["field_corrections"], P1 contract §1.2/§2) and
the screen-reader-friendly structure of the HTML and Word exports."""

from __future__ import annotations

import copy
import csv
import io
import json
import zipfile

import pytest

from app.services import exports
from app.services.export_worker import ROOT, ExportWorker
from app.services.exports import ExportSource, availability, export_filename, write_export

from .test_exports import CROPS, PIC_URL, _Collector, el, job_of, page

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TABLE = r"\begin{tabular}{lll} Item & Qty & Amount \\ Pensel & 40 & 12.00 \\ \end{tabular}"


def value(text, normalized=None, page=0, element=1, evidence=None, source="document"):
    return {"value": text, "normalized": normalized, "page": page, "element": element,
            "evidence": evidence, "source": source}


def item(key, label, kind, values, multiple=False):
    return {"key": key, "label": label, "kind": kind, "multiple": multiple,
            "status": "found" if values else "missing", "values": values}


def fields_job(*, line_items=True, corrections=True, tables=True, **kwargs) -> dict:
    elements = [
        el("Title", "Invois"),
        el("Text", "Invoice No: INV-2024-001"),
        el("Text", "Customer: Ali"),
    ]
    if tables:
        elements.append(el("Table", TABLE))
    job = job_of([page(0, elements)], name="invois-mac.pdf", goal="key_information", **kwargs)
    job["field_request"] = {"category": "invoice", "custom_fields": ["Student ID"]}
    job["fields"] = {
        "version": 1,
        "category": "invoice",
        "custom_fields": ["Student ID"],
        "extracted_at": "2026-12-11T09:00:00Z",
        "method": "rules",
        "items": [
            item("invoice_number", "Invoice number", "reference",
                 [value("INV-2024-001", "INV-2024-001", evidence="Invoice No: INV-2024-001")]),
            item("invoice_date", "Invoice date", "date", [value("01/03/2024", "2024-03-01", evidence="Date: 01/03/2024")]),
            item("due_date", "Due date", "date", []),
            item("supplier_name", "Supplier name", "organisation", []),
            item("customer_name", "Customer name", "name", [value("Ali", element=2, evidence="Customer: Ali")]),
            item("total_amount", "Total amount", "amount",
                 [value("RM 1,250.00", "1250.00", page=0, element=3, evidence="Jumlah: RM 1,250.00")]),
            item("custom:1", "Student ID", "text", [value("=1+1", page=None, element=None)]),
        ],
        "line_items": {
            "columns": ["description", "quantity", "unit_price", "amount"],
            "rows": [{"description": "Pensel", "quantity": "40", "unit_price": "0.30", "amount": "12.00",
                      "page": 0, "table": 1}],
            "source": "document",
        } if line_items else None,
    }
    if corrections:
        job["field_corrections"] = {
            "customer_name": {"values": [value("Siti Aminah", element=2, evidence="Customer: Siti Aminah",
                                               source="user")]},
            "supplier_name": {"values": [value("Syarikat Maju Sdn Bhd", page=None, element=None,
                                               source="ai_inferred")]},
            "line_items": {"rows": [{"description": "Pensel", "quantity": "45", "unit_price": "0.30",
                                     "amount": "13.50", "page": 0, "table": 1}]},
        }
    return job


def export(job, fmt, language="en", crops=None, table=None):
    out = io.BytesIO()
    info = write_export(ExportSource(job=job, crops=crops or {}, language=language), fmt, out, table=table)
    return out.getvalue(), info


def read_csv(data: bytes) -> list[list[str]]:
    assert data.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))


# ── availability and names ──────────────────────────────────────────────────


def test_fields_make_csv_and_xlsx_available_without_tables():
    job = fields_job(tables=False)
    reasons = availability(job, original_available=False)
    assert reasons["csv"] is None and reasons["xlsx"] is None
    job.pop("fields")
    reasons = availability(job, original_available=False)
    assert reasons["csv"] == reasons["xlsx"] == "no_tables"


def test_filenames_with_fields():
    # With tables, the csv export is the key information and the tables in one ZIP.
    assert export_filename(fields_job(), "csv") == "invois-mac-ocr-key-information-and-tables.zip"
    assert export_filename(fields_job(line_items=False), "csv") == "invois-mac-ocr-key-information-and-tables.zip"
    assert export_filename(fields_job(tables=False), "csv") == "invois-mac-ocr-key-information.zip"
    assert export_filename(fields_job(tables=False, line_items=False), "csv") == "invois-mac-ocr-key-information.csv"
    assert export_filename(fields_job(), "csv", table=1) == "invois-mac-ocr-table-1.csv"
    assert export_filename(fields_job(), "xlsx") == "invois-mac-ocr.xlsx"


def test_without_fields_nothing_changes():
    with_none = fields_job()
    with_none["fields"] = None
    without = fields_job()
    without.pop("fields")
    for fmt in ("csv", "md", "html"):
        assert export(with_none, fmt)[0] == export(without, fmt)[0]
    data, info = export(with_none, "csv")
    assert info.filename == "invois-mac-ocr.csv" and read_csv(data)[0] == ["Item", "Qty", "Amount"]
    assert "fields" not in json.loads(export(with_none, "json")[0])


# ── json ────────────────────────────────────────────────────────────────────


def test_json_has_reviewed_fields_and_original_values():
    job = fields_job()
    before = copy.deepcopy(job)
    raw = export(job, "json")[0].decode()
    assert job == before
    doc = json.loads(raw)
    items = {i["key"]: i for i in doc["fields"]["items"]}
    assert items["customer_name"]["values"][0]["value"] == "Siti Aminah"
    assert items["customer_name"]["original_values"][0]["value"] == "Ali"
    assert items["customer_name"]["corrected"] is True and items["invoice_number"]["corrected"] is False
    assert items["supplier_name"]["status"] == "found" and items["supplier_name"]["values"][0]["source"] == "ai_inferred"
    assert items["due_date"]["status"] == "missing"
    assert doc["fields"]["line_items"]["rows"][0]["quantity"] == "45" and doc["fields"]["line_items"]["corrected"]
    for secret in ("owner-secret", "user-secret", "stored_as", "svc-job-secret"):
        assert secret not in raw


# ── csv ─────────────────────────────────────────────────────────────────────


def test_csv_key_information_zip():
    data, info = export(fields_job(), "csv")
    assert info.media_type == "application/zip" and info.filename == "invois-mac-ocr-key-information-and-tables.zip"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        # The key information and the document's tables (previously the tables were left out).
        assert archive.namelist() == ["invois-mac-ocr-key-information.csv", "invois-mac-ocr-line-items.csv",
                                      "invois-mac-ocr-table-1.csv"]
        rows = read_csv(archive.read("invois-mac-ocr-key-information.csv"))
        items = read_csv(archive.read("invois-mac-ocr-line-items.csv"))
        assert read_csv(archive.read("invois-mac-ocr-table-1.csv")) == [["Item", "Qty", "Amount"],
                                                                         ["Pensel", "40", "12.00"]]
    assert rows[0] == ["Field", "Value", "Normalised", "Source", "Page", "Evidence"]
    by_field = {r[0]: r for r in rows[1:]}
    assert by_field["Invoice number"] == ["Invoice number", "INV-2024-001", "INV-2024-001", "From the document", "1",
                                          "Invoice No: INV-2024-001"]
    assert by_field["Customer name"][1:4] == ["Siti Aminah", "", "Entered by user"]
    assert by_field["Supplier name"][3] == "AI-inferred (not found in document text)" and by_field["Supplier name"][4] == ""
    assert by_field["Due date"] == ["Due date", "", "", "Not found", "", ""]
    assert by_field["Student ID"][1] == "'=1+1"  # formula guard
    assert "Ali" not in [r[1] for r in rows]
    assert items == [["Description", "Quantity", "Unit price", "Amount", "Page", "Table"],
                     ["Pensel", "45", "0.30", "13.50", "1", "1"]]


def test_csv_key_information_single_file_in_malay():
    data, info = export(fields_job(line_items=False, tables=False), "csv", "ms")
    assert info.filename == "invois-mac-ocr-key-information.csv" and info.media_type.startswith("text/csv")
    rows = read_csv(data)
    assert rows[0] == ["Medan", "Nilai", "Nilai piawai", "Sumber", "Halaman", "Bukti"]
    by_field = {r[0]: r for r in rows[1:]}
    assert by_field["Nombor invois"][3] == "Daripada dokumen"
    assert by_field["Tarikh akhir bayaran"][3] == "Tidak ditemui"
    assert by_field["Nama pelanggan"][3] == "Dimasukkan oleh pengguna"
    assert by_field["Nama pembekal"][3] == "Disimpulkan oleh AI (tidak ditemui dalam teks dokumen)"
    assert "Student ID" in by_field  # custom label as the user wrote it


def test_csv_single_table_unchanged_with_fields():
    data, info = export(fields_job(), "csv", table=1)
    assert info.filename == "invois-mac-ocr-table-1.csv"
    assert read_csv(data) == [["Item", "Qty", "Amount"], ["Pensel", "40", "12.00"]]


# ── xlsx ────────────────────────────────────────────────────────────────────


def _no_formulas(wb):
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (ws.title, cell.coordinate)


def test_xlsx_key_information_sheets():
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(export(fields_job(), "xlsx")[0]))
    assert wb.sheetnames == ["Contents", "Key information", "Line items", "Table 1"]
    summary = [[c.value for c in r] for r in wb["Contents"].iter_rows()]
    assert ["Document type", "Invoice"] in [r[:2] for r in summary]
    ws = wb["Key information"]
    assert [c.value for c in ws[1]] == ["Field", "Value", "Normalised", "Source", "Page", "Evidence"]
    assert ws.freeze_panes == "A2" and ws["A1"].font.b
    rows = {r[0]: r for r in ([c.value for c in row] for row in ws.iter_rows(min_row=2))}
    assert rows["Customer name"][1] == "Siti Aminah"
    assert rows["Total amount"][1] == "RM 1,250.00" and rows["Total amount"][2] == 1250.0
    assert rows["Invoice date"][2].date().isoformat() == "2024-03-01"
    assert rows["Invoice number"][4] == 1
    assert rows["Due date"][1] is None and rows["Due date"][3] == "Not found"
    assert rows["Student ID"][1] == "=1+1"
    assert all(r[1] != "Ali" for r in rows.values())
    items = wb["Line items"]
    assert [c.value for c in items[2]] == ["Pensel", 45, 0.3, 13.5, 1, 1]
    _no_formulas(wb)


def test_xlsx_fields_only_and_malay():
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(export(fields_job(tables=False, line_items=False), "xlsx", "ms")[0]))
    assert wb.sheetnames == ["Kandungan", "Maklumat penting"]
    ws = wb["Maklumat penting"]
    assert [c.value for c in ws[1]] == ["Medan", "Nilai", "Nilai piawai", "Sumber", "Halaman", "Bukti"]
    assert "Tidak ditemui" in [c.value for c in ws["D"]]
    _no_formulas(wb)
    wb = load_workbook(io.BytesIO(export(fields_job(), "xlsx", "ms")[0]))
    assert wb.sheetnames == ["Kandungan", "Maklumat penting", "Butiran item", "Jadual 1"]


# ── md ──────────────────────────────────────────────────────────────────────


def test_markdown_key_information():
    text = export(fields_job(), "md")[0].decode()
    assert text.startswith("## Key information\n\n*Document type: Invoice*\n\n| Field | Value |")
    assert "| Customer name | Siti Aminah |   | Entered by user | 1 | Customer: Siti Aminah |" in text
    assert "### Line items" in text and "| Pensel | 45 | 0.30 | 13.50 | 1 | 1 |" in text
    assert "| Ali |" not in text
    assert text.index("Key information") < text.index("# Invois")
    malay = export(fields_job(), "md", "ms")[0].decode()
    assert malay.startswith("## Maklumat penting") and "Tidak ditemui" in malay and "### Butiran item" in malay


# ── html ────────────────────────────────────────────────────────────────────


def _html(job, language="en", crops=None):
    html = export(job, "html", language, crops)[0].decode()
    parser = _Collector()
    parser.feed(html)
    return html, parser


def test_html_key_information():
    html, parser = _html(fields_job())
    text = "".join(parser.text)
    assert html.index('class="key-information"') < html.index('class="page"')
    assert "Siti Aminah" in text and "Entered by user" in text and "Not found" in text
    assert "AI-inferred (not found in document text)" in text and ">Ali<" not in html
    row_headers = [a for t, a in parser.tags if t == "th" and a.get("scope") == "row"]
    assert len(row_headers) == 7
    assert "Key information" in text and "Line items" in text
    _, malay = _html(fields_job(), "ms")
    text = "".join(malay.text)
    assert "Maklumat penting" in text and "Butiran item" in text and "Dimasukkan oleh pengguna" in text


class _Outline(_Collector):
    """Also records the text of each heading and the nesting of tags."""

    def __init__(self):
        super().__init__()
        self.stack: list[str] = []
        self.headings: list[int] = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.headings.append(int(tag[1]))
        if tag not in ("meta", "img", "br", "link"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack.pop() != tag:
                pass


def test_html_accessibility_structure():
    job = job_of([
        page(0, [
            el("Title", "Laporan"),
            el("Section-header", "Bahagian A"),
            el("Caption", "Rajah 1: sebelum gambar"),
            el("Picture", "", image_url=PIC_URL, description="Carta bar"),
            el("Formula", r"\(x^2\)"),
            el("Caption", "Jadual 1: Jualan"),
            el("Table", TABLE),
            el("Text", "Halaman 1", raw_type="Page-footer"),
        ]),
        page(1, [el("Section-header", "Bahagian B"), el("Text", "Teks")]),
    ])
    job["fields"] = fields_job()["fields"]
    html, _ = _html(job, crops=CROPS)
    parser = _Outline()
    parser.feed(html)
    tags = parser.tags
    names = [t for t, _ in tags]
    assert names.count("main") == 1
    navs = [a for t, a in tags if t == "nav"]
    assert navs == [{"class": "toc", "aria-label": "Contents"}]
    links = [a["href"] for t, a in tags if t == "a"]
    ids = {a.get("id") for t, a in tags if t in ("h1", "h2", "h3")}
    assert links and all(link[1:] in ids for link in links)
    # Heading levels never skip (the first is h1, each one at most one deeper than the one before).
    levels = parser.headings
    assert levels[0] == 1
    assert all(b <= a + 1 for a, b in zip(levels, levels[1:])), levels
    # Caption directly before the picture is its figcaption; the generated description is labelled.
    figure = html[html.index("<figure>"): html.index("</figure>")]
    assert "<figcaption>" in figure and "Rajah 1: sebelum gambar" in figure
    assert "Image description (generated):" in figure and 'class="generated"' in figure
    assert '<p class="caption">Rajah 1' in figure
    # Formula: MathML (role="math", the readable text as alttext); the LaTeX in <details>.
    maths = [a for t, a in tags if a.get("role") == "math"]
    assert maths == [{"xmlns": "http://www.w3.org/1998/Math/MathML", "display": "block", "role": "math",
                      "alttext": "x²"}]
    assert "<details>" in html
    # Tables: caption and header scope.
    assert "<caption" in html and 'scope="col"' in html
    assert "Jadual 1: Jualan</caption>" in html
    # Page furniture is labelled as such.
    assert '<p class="page-furniture"><span class="furniture-label" lang="en">Page footer:</span> Halaman 1</p>' in html
    for claim in ("WCAG", "PDF/UA", "compliant"):
        assert claim not in html


def test_html_has_no_toc_with_few_headings():
    job = job_of([page(0, [el("Text", "Teks sahaja")])])
    _, parser = _html(job)
    assert "nav" not in [t for t, _ in parser.tags]


# ── docx ────────────────────────────────────────────────────────────────────


def _docx(job, language="en", crops=None):
    from docx import Document

    return Document(io.BytesIO(export(job, "docx", language, crops)[0]))


def _level(paragraph) -> int | None:
    name = paragraph.style.name
    if name.startswith("Heading "):
        return int(name.split()[1])
    ppr = paragraph._p.pPr
    outline = ppr.find(f"{W}outlineLvl") if ppr is not None else None
    return int(outline.get(f"{W}val")) + 1 if outline is not None else None


def test_docx_key_information_and_structure():
    job = fields_job()
    job["result"]["pages"][0]["elements"] += [
        el("Section-header", "Butiran"),
        el("Caption", "Rajah 1"),
        el("Picture", "", image_url=PIC_URL, description="Carta bar"),
        el("Text", "Halaman 1", raw_type="Page-footer"),
    ]
    doc = _docx(job, crops=CROPS)
    paragraphs = [(p.style.name, p.text) for p in doc.paragraphs]
    assert paragraphs[0] == ("Heading 1", "Key information")
    assert ("Normal", "Document type: Invoice") in paragraphs
    assert ("Heading 2", "Line items") in paragraphs
    assert ("Title", "Invois") in paragraphs and ("Heading 2", "Butiran") in paragraphs
    assert ("Caption", "Rajah 1") in paragraphs
    assert ("Generated description", "Image description (generated): Carta bar") in paragraphs
    levels = [lvl for lvl in (_level(p) for p in doc.paragraphs) if lvl]
    assert levels[0] == 1 and all(b <= a + 1 for a, b in zip(levels, levels[1:])), levels

    key_table, line_table, data_table = doc.tables
    assert [c.text for c in key_table.rows[0].cells] == ["Field", "Value", "Normalised", "Source", "Page", "Evidence"]
    cells = [[c.text for c in row.cells] for row in key_table.rows]
    assert ["Customer name", "Siti Aminah", "", "Entered by user", "1", "Customer: Siti Aminah"] in cells
    assert not any(row[1] == "Ali" for row in cells)
    assert [c.text for c in line_table.rows[1].cells] == ["Pensel", "45", "0.30", "13.50", "1", "1"]
    for table in doc.tables:
        assert table.rows[0]._tr.trPr.find(f"{W}tblHeader") is not None
    assert doc.core_properties.title == "invois-mac.pdf" and doc.core_properties.language == "en"
    assert doc.inline_shapes[0]._inline.docPr.get("descr") == "Carta bar"

    malay = _docx(job, "ms", crops=CROPS)
    texts = [p.text for p in malay.paragraphs]
    assert texts[0] == "Maklumat penting" and "Jenis dokumen: Invois" in texts and "Butiran item" in texts
    assert "Huraian imej (dijana): Carta bar" in texts and "Pengaki halaman: Halaman 1" in texts
    assert [c.text for c in malay.tables[0].rows[0].cells][0] == "Medan"
    assert malay.core_properties.language == "ms"


def test_docx_without_title_uses_heading_1_for_sections():
    doc = _docx(job_of([page(0, [el("Section-header", "Bahagian"), el("Text", "x")])]))
    assert doc.paragraphs[0].style.name == "Heading 1"


# ── batch ZIP ───────────────────────────────────────────────────────────────


class _ScratchFiles:
    def __init__(self, root):
        self.root = root
        self.n = 0

    def new_temp_path(self):
        self.n += 1
        return self.root / f"scratch-{self.n}"

    def discard(self, path):
        path.unlink(missing_ok=True)


@pytest.mark.parametrize("language, header", [("en", "Field"), ("ms", "Medan")])
def test_batch_zip_csv_includes_key_information(tmp_path, language, header):
    worker = ExportWorker(None, None, None, _ScratchFiles(tmp_path), None)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        first = worker._write_entries(archive, ExportSource(job=fields_job(), language=language), "csv", "invois")
    assert first == "invois-key-information.csv"
    with zipfile.ZipFile(buffer) as archive:
        assert archive.namelist() == [
            f"{ROOT}/invois-key-information.csv", f"{ROOT}/invois-line-items.csv", f"{ROOT}/invois-table-1.csv"
        ]
        rows = read_csv(archive.read(f"{ROOT}/invois-key-information.csv"))
        assert rows[0][0] == header and any(r[1] == "Siti Aminah" for r in rows)
        assert read_csv(archive.read(f"{ROOT}/invois-line-items.csv"))[1][1] == "45"
    assert list(tmp_path.iterdir()) == []  # scratch files removed

    # A document with key information but no tables is exported (not skipped as "no_tables").
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        worker._write_entries(archive, ExportSource(job=fields_job(tables=False, line_items=False)), "csv", "x")
    with zipfile.ZipFile(buffer) as archive:
        assert archive.namelist() == [f"{ROOT}/x-key-information.csv"]
    assert exports.key_information_csv(fields_job(tables=False)) and not exports.key_information_csv(job_of([]))
