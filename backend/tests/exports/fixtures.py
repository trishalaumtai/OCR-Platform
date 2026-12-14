"""Synthetic export test documents T01–T24 (no real or client documents).

Each fixture is a stored job (the shape the platform keeps: OCR result, corrections, key
information) plus the picture crops its pictures need and what a correct export must contain:

- ``text``: strings every text-bearing format must contain (TXT, Markdown, HTML, Word, JSON...).
- ``headings``: Title / Section-header texts, in order.
- ``tables``: each table as rows of cell text (merged areas: text in the top-left cell), as the
  Excel and CSV exports must hold it.
- ``formulas``: LaTeX sources that must survive (JSON, LaTeX, Markdown).
- ``pictures``: how many picture elements have a crop.
- ``absent``: strings no export may contain (replaced by a correction, never-invented values,
  private ids).

Values are written the way the OCR service returns them (LaTeX ``tabular`` tables, ``\\(...\\)``
formulas, ``/media/<job>/picture_N.png`` picture URLs, bounding boxes as 0–1 fractions).
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Callable

from PIL import Image, ImageDraw

SERVICE_JOB = "svc-qa-0001"
PRIVATE = ("owner-secret", "user-secret", "files/secret-stored-path.bin")


@dataclass
class Fixture:
    id: str
    title: str
    job: dict
    crops: dict[str, bytes] = field(default_factory=dict)
    text: list[str] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    formulas: list[str] = field(default_factory=list)
    pictures: int = 0
    absent: list[str] = field(default_factory=list)
    # False when ``tables`` is not listed (T22 has generated tables; only their count matters).
    check_tables: bool = True


# ── Builders ────────────────────────────────────────────────────────────────


def el(kind: str, text: str = "", bbox=(0.1, 0.1, 0.9, 0.14), **extra) -> dict:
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


def flow(elements: list[dict], top=0.06, gap=0.012) -> list[dict]:
    """Gives the elements stacked, non-overlapping boxes down the page (reading order = list order)."""
    y = top
    for element in elements:
        if element.get("bbox") is None:
            continue
        b = element["bbox"]
        height = max(0.02, b["ymax"] - b["ymin"])
        b["ymin"], b["ymax"] = round(y, 4), round(min(0.98, y + height), 4)
        y = min(0.96, y + height + gap)
    return elements


def page(number: int, elements: list[dict], *, text_layer=False, quality="ok", stack=True) -> dict:
    return {
        "page_number": number,
        "text_layer_available": text_layer,
        "trimmed": None,
        "quality": quality,
        "elements": flow(elements) if stack else elements,
    }


def job_of(pages: list[dict], *, name: str, fmt="pdf", corrections=None, goal="editable_copy", warnings=None):
    return {
        "id": "job-qa-0001",
        "owner": "owner-secret",
        "user_id": "user-secret",
        "status": "done",
        "goal": goal,
        "options": {},
        "result_job_id": SERVICE_JOB,
        "corrections": corrections or {},
        "created_at": "2026-12-14T09:00:00.000000Z",
        "completed_at": "2026-12-14T09:00:05.000000Z",
        "file": {"name": name, "content_type": "application/pdf", "detected_format": fmt, "size_bytes": 1000,
                 "sha256": "0" * 64, "stored_as": "files/secret-stored-path.bin"},
        "result": {"document_name": name, "page_count": len(pages), "mode_used": "auto", "job_id": SERVICE_JOB,
                   "pages": pages, "parser": "nemotron-parse", "parser_version": "1", "warnings": warnings or []},
    }


def tabular(rows: list[list[str]], spec: str | None = None) -> str:
    """A LaTeX table the way the OCR service writes one (header row first, \\hline rules)."""
    width = max(len(r) for r in rows)
    lines = [" & ".join(row) + r" \\" for row in rows]
    return "\\begin{tabular}{" + (spec or "l" * width) + "}\n\\hline\n" + lines[0] + "\n\\hline\n" + "\n".join(
        lines[1:]) + "\n\\hline\n\\end{tabular}"


def picture_png(width=480, height=300, seed=0) -> bytes:
    """A small synthetic picture (shapes, no text)."""
    image = Image.new("RGB", (width, height), (225 - seed * 10 % 60, 235, 245))
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, int(height * 0.7), width, height], fill=(90, 150, 90))
    draw.ellipse([int(width * 0.7), 20, int(width * 0.7) + 60, 80], fill=(245, 190, 40))
    draw.polygon([(40, int(height * 0.7)), (int(width * 0.35), 60), (int(width * 0.6), int(height * 0.7))],
                 fill=(140 + seed * 9 % 80, 100, 80))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def picture(n: int, *, description="", caption_text="", bbox=(0.2, 0.2, 0.8, 0.45)) -> dict:
    return el("Picture", caption_text, bbox, image_url=f"/media/{SERVICE_JOB}/picture_{n}.png",
              description=description)


def crops_for(job: dict, **sizes) -> dict[str, bytes]:
    crops = {}
    for p in job["result"]["pages"]:
        for e in p["elements"]:
            if e["type"] == "Picture" and e.get("image_url"):
                n = int(e["image_url"].rsplit("_", 1)[1].split(".")[0])
                w, h = sizes.get(f"p{n}", (480, 300))
                crops[e["image_url"]] = picture_png(w, h, seed=n)
    return crops


def with_fields(job: dict, category: str) -> dict:
    from app.services.fields.rules import extract_fields

    job["goal"] = "key_information"
    job["field_request"] = {"category": category, "custom_fields": []}
    job["fields"] = extract_fields(job, category, [])
    return job


# ── The documents ───────────────────────────────────────────────────────────

LETTER_BODY = [
    "Dear Ms Tan,",
    "Thank you for your enquiry about the community hall booking for the annual meeting. We are pleased "
    "to confirm that the main hall is available on Saturday, 14 March 2026, from 9.00 am to 1.00 pm.",
    "The booking fee is RM 350.00, payable by bank transfer before 1 March 2026. Please quote reference "
    "HALL-2026-0042 with your payment.",
    "Yours sincerely,",
    "Ahmad Zulkifli",
]


def t01() -> Fixture:
    elements = [el("Title", "Hall Booking Confirmation"), el("Text", "12 February 2026")]
    elements += [el("Text", p, (0.1, 0, 0.9, 0.06 if len(p) > 80 else 0.03)) for p in LETTER_BODY]
    job = job_of([page(0, elements)], name="hall-booking-letter.pdf")
    return Fixture("T01", "Simple letter", job, text=["Dear Ms Tan,", "HALL-2026-0042", "RM 350.00", "Ahmad Zulkifli"],
                   headings=["Hall Booking Confirmation"])


def t02() -> Fixture:
    pages = []
    for n in range(4):
        elements = [el("Section-header", f"{n + 1}. Section {['Introduction', 'Method', 'Findings', 'Conclusion'][n]}")]
        for k in range(3):
            elements.append(el("Text", f"Paragraph {k + 1} of section {n + 1}. The survey covered twelve districts "
                                       f"and {120 + n * 10 + k} households answered every question.", (0.1, 0, 0.9, 0.06)))
        elements.append(el("Text", f"Annual Survey Report 2025 · page {n + 1}", (0.1, 0.95, 0.9, 0.97),
                           raw_type="page-footer"))
        pages.append(page(n, elements))
    pages[0]["elements"].insert(0, el("Title", "Annual Survey Report 2025"))
    job = job_of(pages, name="annual-survey-report.pdf")
    return Fixture("T02", "Multi-page report", job,
                   text=["Paragraph 1 of section 1.", "Paragraph 3 of section 4.", "152 households"],
                   headings=["Annual Survey Report 2025", "1. Section Introduction", "2. Section Method",
                             "3. Section Findings", "4. Section Conclusion"])


FINANCIAL = [
    ["Item", "2025 (RM)", "2024 (RM)"],
    ["Revenue", "1,254,300.50", "1,108,920.00"],
    ["Cost of sales", "(742,118.25)", "(655,400.10)"],
    ["Gross profit", "512,182.25", "453,519.90"],
    ["Other income", "12,500.00", "-"],
    ["Administrative expenses", "(201,334.07)", "(188,002.45)"],
    ["Finance costs", "(8,250.00)", "(9,100.00)"],
    ["Profit before tax", "315,098.18", "256,417.45"],
    ["Tax expense", "(75,623.56)", "(61,540.19)"],
    ["Profit for the year", "239,474.62", "194,877.26"],
    ["Gross margin", "40.8%", "40.9%"],
]


def t03() -> Fixture:
    elements = [el("Title", "Statement of Profit or Loss"),
                el("Text", "For the financial year ended 31 December 2025"),
                el("Caption", "Table 1: Statement of profit or loss"),
                el("Table", tabular(FINANCIAL, "lrr"), (0.1, 0, 0.9, 0.45))]
    job = job_of([page(0, elements)], name="financial-statement-2025.pdf")
    return Fixture("T03", "Financial statement", job, text=["Statement of Profit or Loss"],
                   headings=["Statement of Profit or Loss"], tables=[FINANCIAL],
                   absent=["742118.25"])  # never turned into a bare number in text formats


def long_rows(count: int) -> list[list[str]]:
    rows = [["No.", "Date", "Reference", "Description", "Amount (RM)"]]
    for i in range(1, count + 1):
        rows.append([str(i), f"{(i % 28) + 1:02d}/{(i % 12) + 1:02d}/2025", f"REF-{i:06d}",
                     f"Supplies order {i} for branch {i % 9 + 1}", f"{(i * 37.15) % 5000:,.2f}"])
    return rows


def t04() -> Fixture:
    rows = long_rows(300)
    # The OCR service returns a long table page by page: 3 pages of 100 rows, header repeated.
    pages = []
    for n in range(3):
        part = [rows[0]] + rows[1 + n * 100: 1 + (n + 1) * 100]
        elements = ([el("Title", "Purchases Register 2025")] if n == 0 else []) + [
            el("Table", tabular(part), (0.05, 0, 0.95, 0.9))]
        pages.append(page(n, elements))
    job = job_of(pages, name="purchases-register.pdf")
    return Fixture("T04", "Long table", job, text=["REF-000001", "REF-000300"],
                   tables=[[rows[0]] + rows[1 + n * 100: 1 + (n + 1) * 100] for n in range(3)])


MERGED_LATEX = r"""\begin{tabular}{|l|c|c|c|c|}
\hline
\multirow{2}{*}{Region} & \multicolumn{2}{c|}{Sales (units)} & \multicolumn{2}{c|}{Revenue (RM)} \\ \cline{2-5}
 & 2024 & 2025 & 2024 & 2025 \\
\hline
North & 1,200 & 1,350 & 84,000.00 & 94,500.00 \\
South & 980 & 1,100 & 68,600.00 & 77,000.00 \\
\hline
\multicolumn{3}{|r|}{Total} & 152,600.00 & 171,500.00 \\
\hline
\end{tabular}"""
MERGED_ROWS = [
    ["Region", "Sales (units)", "", "Revenue (RM)", ""],
    ["", "2024", "2025", "2024", "2025"],
    ["North", "1,200", "1,350", "84,000.00", "94,500.00"],
    ["South", "980", "1,100", "68,600.00", "77,000.00"],
    ["Total", "", "", "152,600.00", "171,500.00"],
]


def t05() -> Fixture:
    job = job_of([page(0, [el("Title", "Regional Sales Summary"),
                           el("Table", MERGED_LATEX, (0.1, 0, 0.9, 0.3))])], name="regional-sales.pdf")
    return Fixture("T05", "Merged-cell table", job, text=["Regional Sales Summary", "171,500.00"],
                   tables=[MERGED_ROWS])


STAFF = [["Name", "Department", "Ext."], ["Aminah Yusof", "Finance", "2104"], ["Daniel Lim", "IT", "2210"]]
ASSETS = [["Asset", "Location", "Value (RM)"], ["Laptop", "Level 3", "4,200.00"], ["Projector", "Hall A", "2,850.00"]]
BUDGET = [["Quarter", "Budget", "Actual"], ["Q1", "50,000", "47,320"], ["Q2", "55,000", "58,910"]]


def t06() -> Fixture:
    elements = [el("Title", "Department Fact Sheet"),
                el("Caption", "Table 1: Staff directory"), el("Table", tabular(STAFF), (0.1, 0, 0.9, 0.12)),
                el("Caption", "Table 2: Asset register"), el("Table", tabular(ASSETS), (0.1, 0, 0.9, 0.12)),
                el("Caption", "Table 3: Budget versus actual"), el("Table", tabular(BUDGET), (0.1, 0, 0.9, 0.12))]
    job = job_of([page(0, elements)], name="department-fact-sheet.pdf")
    return Fixture("T06", "Multiple tables", job, text=["Aminah Yusof", "Projector", "58,910"],
                   tables=[STAFF, ASSETS, BUDGET])


LEDGER = [
    ["Date", "Voucher", "Account code", "Particulars", "Debit", "Credit", "Balance"],
    ["01/01/2025", "JV-0001", "0012345", "Opening balance", "", "", "10,000.00"],
    ["03/01/2025", "PV-0193", "0040001", "Stationery", "245.80", "", "9,754.20"],
    ["15/01/2025", "RV-0077", "0012345", "Customer receipt", "", "3,500.00", "13,254.20"],
    ["31/01/2025", "JV-0009", "1234567890123456", "Bank charges", "12.50", "", "13,241.70"],
    ["31/01/2025", "JV-0010", "00007", "Reversal", "", "-45.00", "13,196.70"],
]


def t07() -> Fixture:
    job = job_of([page(0, [el("Title", "General Ledger January 2025"),
                           el("Table", tabular(LEDGER), (0.05, 0, 0.95, 0.3))])], name="general-ledger-jan-2025.pdf")
    return Fixture("T07", "Ledger", job, text=["JV-0001", "0012345", "1234567890123456"], tables=[LEDGER],
                   absent=["1.23456789012346E+15", "1.23457E+15"])


FORMULAS = [
    r"\(x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}\)",
    r"\[\int_0^1 x^2\,dx=\frac{1}{3}\]",
    r"\[A=\begin{pmatrix}1 & 2\\ 3 & 4\end{pmatrix}\]",
    r"\(e^{i\pi}+1=0\)",
]


def t08() -> Fixture:
    elements = [el("Title", "Algebra Revision Notes"), el("Section-header", "Quadratic equations"),
                el("Text", "The roots of a x squared plus b x plus c are given by the quadratic formula:"),
                el("Formula", FORMULAS[0]), el("Section-header", "Integration"), el("Formula", FORMULAS[1]),
                el("Section-header", "Matrices"), el("Text", "A two by two matrix is written as:"),
                el("Formula", FORMULAS[2]), el("Text", "Euler's identity links five constants:"), el("Formula", FORMULAS[3])]
    job = job_of([page(0, elements)], name="algebra-notes.pdf")
    return Fixture("T08", "Mathematics document", job, text=["quadratic formula", "Euler's identity"],
                   headings=["Algebra Revision Notes", "Quadratic equations", "Integration", "Matrices"],
                   formulas=FORMULAS)


def t09() -> Fixture:
    elements = [el("Title", "Chapter 3: The Water Cycle"), el("Section-header", "3.1 Evaporation"),
                el("Text", "Heat from the sun turns water in oceans, lakes and rivers into water vapour.",
                   (0.1, 0, 0.9, 0.05)),
                picture(0, description="A diagram showing the sun heating the sea and vapour rising.",
                        bbox=(0.2, 0, 0.8, 0.3)),
                el("Caption", "Figure 3.1: Evaporation from the sea"),
                el("Section-header", "3.2 Condensation"),
                el("Text", "As vapour rises it cools and condenses into tiny droplets that form clouds.",
                   (0.1, 0, 0.9, 0.05)),
                el("Text", "Key terms", raw_type="list-item"), el("Text", "evaporation", raw_type="list-item"),
                el("Text", "condensation", raw_type="list-item")]
    job = job_of([page(0, elements)], name="science-textbook-ch3.pdf")
    return Fixture("T09", "Textbook page", job, crops=crops_for(job),
                   text=["Heat from the sun", "Figure 3.1: Evaporation from the sea", "condensation"],
                   headings=["Chapter 3: The Water Cycle", "3.1 Evaporation", "3.2 Condensation"], pictures=1)


def t10() -> Fixture:
    elements = [el("Text", "The labelled parts of a flowering plant are shown below.", (0.1, 0, 0.9, 0.04)),
                picture(0, bbox=(0.25, 0, 0.75, 0.35)),
                el("Caption", "Figure 1: Parts of a flowering plant (A petal, B stem, C leaf, D root)")]
    job = job_of([page(0, elements)], name="plant-diagram.png", fmt="png")
    return Fixture("T10", "Labelled figure", job, crops=crops_for(job, p0=(640, 900)),
                   text=["Figure 1: Parts of a flowering plant"], pictures=1)


def t11() -> Fixture:
    elements = [el("Section-header", "Leave application process"),
                el("Text", "1. Staff submit the form.", (0.1, 0, 0.9, 0.03)),
                picture(0, description="A flowchart: submit, supervisor review, HR approval, done.",
                        bbox=(0.15, 0, 0.85, 0.4)),
                el("Text", "2. The supervisor reviews it within three working days.", (0.1, 0, 0.9, 0.03)),
                el("Text", "3. HR records the approved leave.", (0.1, 0, 0.9, 0.03))]
    job = job_of([page(0, elements)], name="leave-flowchart.pdf")
    return Fixture("T11", "Flowchart", job, crops=crops_for(job, p0=(700, 520)),
                   text=["1. Staff submit the form.", "2. The supervisor reviews", "3. HR records"],
                   headings=["Leave application process"], pictures=1)


def t12() -> Fixture:
    elements = [el("Title", "BORANG PERMOHONAN LESEN PERNIAGAAN"),
                el("Text", "Nama pemohon: Siti Nurhaliza binti Ahmad"),
                el("Text", "No. Kad Pengenalan: 900101-14-5678"),
                el("Text", "Alamat: No. 12, Jalan Melati 3, 43000 Kajang, Selangor"),
                el("Text", "Jenis perniagaan: Kedai runcit"),
                el("Text", "Tarikh permohonan: 05/01/2026")]
    job = with_fields(job_of([page(0, elements)], name="borang-lesen.pdf"), "government_form")
    return Fixture("T12", "Government form", job,
                   text=["Siti Nurhaliza binti Ahmad", "900101-14-5678", "43000 Kajang"],
                   headings=["BORANG PERMOHONAN LESEN PERNIAGAAN"])


INVOICE_ITEMS = [["Description", "Qty", "Unit Price", "Amount"], ["A4 Paper (ream)", "10", "12.50", "125.00"],
                 ["Blue Pen (box)", "4", "18.90", "75.60"], ["Stapler", "2", "24.00", "48.00"]]


def t13() -> Fixture:
    elements = [el("Title", "TAX INVOICE"), el("Text", "Kedai Alat Tulis Maju Sdn Bhd"),
                el("Text", "Invoice No: INV-2026-0107"), el("Text", "Invoice Date: 20/01/2026"),
                el("Text", "Bill To: Syarikat Contoh Sdn Bhd"), el("Table", tabular(INVOICE_ITEMS, "lrrr"),
                                                                    (0.1, 0, 0.9, 0.15)),
                el("Text", "Subtotal: RM 248.60"), el("Text", "SST 6%: RM 14.92"), el("Text", "Total: RM 263.52")]
    job = with_fields(job_of([page(0, elements)], name="invoice-inv-2026-0107.pdf"), "invoice")
    return Fixture("T13", "Invoice", job, text=["INV-2026-0107", "RM 263.52", "Blue Pen (box)"],
                   tables=[INVOICE_ITEMS])


RECEIPT_ITEMS = [["Item", "Qty", "RM"], ["Nasi lemak", "2", "9.00"], ["Teh tarik", "2", "4.40"],
                 ["Roti canai", "3", "4.50"], ["TOTAL", "", "17.90"]]


def t14() -> Fixture:
    elements = [el("Title", "RESTORAN SELERA KITA"), el("Text", "Resit No: R-88231"),
                el("Text", "Tarikh: 03/02/2026 08:14"), el("Table", tabular(RECEIPT_ITEMS, "lrr"), (0.2, 0, 0.8, 0.2)),
                el("Text", "Tunai: RM 20.00"), el("Text", "Baki: RM 2.10"), el("Text", "Terima kasih!")]
    job = with_fields(job_of([page(0, elements)], name="resit-restoran.jpg", fmt="jpg"), "receipt")
    return Fixture("T14", "Receipt", job, text=["R-88231", "Teh tarik", "Terima kasih!"], tables=[RECEIPT_ITEMS])


def t15() -> Fixture:
    left = [el("Section-header", "Flood relief reaches villages", (0.05, 0.1, 0.48, 0.13)),
            el("Text", "Volunteers delivered food packs to four villages on Monday after the river level fell.",
               (0.05, 0.14, 0.48, 0.3)),
            el("Text", "The district office said roads would reopen by Wednesday.", (0.05, 0.31, 0.48, 0.4))]
    right = [el("Section-header", "New library opens", (0.52, 0.1, 0.95, 0.13)),
             el("Text", "The town's new library opened with more than 8,000 books and a children's corner.",
                (0.52, 0.14, 0.95, 0.3)),
             el("Text", "Opening hours are 9 am to 6 pm, Tuesday to Sunday.", (0.52, 0.31, 0.95, 0.4))]
    elements = [el("Title", "The Valley Gazette", (0.05, 0.02, 0.95, 0.07))] + left + right
    job = job_of([page(0, elements, stack=False)], name="valley-gazette.pdf")
    return Fixture("T15", "Newspaper-style document", job,
                   text=["Volunteers delivered food packs", "8,000 books", "Tuesday to Sunday"],
                   headings=["The Valley Gazette", "Flood relief reaches villages", "New library opens"])


def t16() -> Fixture:
    elements = [el("Title", "Quarterly Newsletter"),
                el("Text", "Our café’s new menu — “simple, fresh, local” — launched at 10:30 am. Prices start "
                           "at £4.50 / €5.20 / $5.90.", (0.1, 0, 0.9, 0.05)),
                el("Text", "Smart quotes, an em dash — and an ellipsis… all stay as written.", (0.1, 0, 0.9, 0.04))]
    job = job_of([page(0, elements)], name="quarterly-newsletter.pdf")
    return Fixture("T16", "English document", job, text=["café’s", "“simple, fresh, local”", "£4.50", "…"],
                   headings=["Quarterly Newsletter"])


def t17() -> Fixture:
    elements = [el("Title", "Laporan Tahunan Persatuan Penduduk"),
                el("Section-header", "Ringkasan aktiviti"),
                el("Text", "Sepanjang tahun ini, persatuan telah menganjurkan gotong-royong, majlis berbuka puasa "
                           "dan kelas tuisyen percuma untuk murid sekolah rendah.", (0.1, 0, 0.9, 0.06)),
                el("Section-header", "Kewangan"),
                el("Table", tabular([["Perkara", "Jumlah (RM)"], ["Yuran ahli", "4,800.00"],
                                     ["Sumbangan", "2,150.50"], ["Perbelanjaan", "(5,320.00)"]]), (0.1, 0, 0.9, 0.12))]
    job = job_of([page(0, elements)], name="laporan-tahunan.pdf")
    return Fixture("T17", "Bahasa Melayu document", job, text=["gotong-royong", "Yuran ahli", "(5,320.00)"],
                   headings=["Laporan Tahunan Persatuan Penduduk", "Ringkasan aktiviti", "Kewangan"],
                   tables=[[["Perkara", "Jumlah (RM)"], ["Yuran ahli", "4,800.00"], ["Sumbangan", "2,150.50"],
                            ["Perbelanjaan", "(5,320.00)"]]])


def t18() -> Fixture:
    elements = [el("Title", "Notis Mesyuarat / Meeting Notice"),
                el("Text", "Mesyuarat Agung akan diadakan pada 15 Mac 2026. The AGM will be held on 15 March 2026.",
                   (0.1, 0, 0.9, 0.05)),
                el("Text", "会议地点：多功能厅 · இடம்: பல்நோக்கு மண்டபம் · Tempat: Dewan Serbaguna",
                   (0.1, 0, 0.9, 0.04)),
                el("Text", "Temperature 24 °C ± 2 °C; area 120 m²; ratio ≥ 3:1; résumé, naïve, Zürich.",
                   (0.1, 0, 0.9, 0.04))]
    job = job_of([page(0, elements)], name="notis-mesyuarat.pdf")
    return Fixture("T18", "Mixed-language document", job,
                   text=["Mesyuarat Agung", "会议地点", "பல்நோக்கு", "± 2 °C", "m²", "≥", "Zürich"])


def t19() -> Fixture:
    elements = [el("Text", "Rec ived from: Mr. K mal", confidence=0.41),
                el("Table", tabular([["Item", "Amount"], ["Fees", ""], ["Late charge", "1?.00"]]), (0.1, 0, 0.9, 0.1)),
                el("Text", "Signature: ______", confidence=0.38)]
    job = job_of([page(0, elements, quality="poor")], name="faded-receipt.jpg", fmt="jpg",
                 warnings=["page 0: the image is blurred; some text may be missing"])
    return Fixture("T19", "Poor-quality OCR", job, text=["Rec ived from: Mr. K mal", "1?.00", "Signature: ______"],
                   tables=[[["Item", "Amount"], ["Fees", ""], ["Late charge", "1?.00"]]])


def t20() -> Fixture:
    elements = [el("Title", "Meeting Minuts"), el("Text", "Atendees: Aisha, Ben, Chong"),
                el("Table", tabular([["Action", "Owner"], ["Book venue", "Ben"]]), (0.1, 0, 0.9, 0.08))]
    corrected_table = tabular([["Action", "Owner"], ["Book venue", "Chong"]])
    job = job_of([page(0, elements)], name="meeting-minutes.pdf",
                 corrections={"0:0": "Meeting Minutes", "0:1": "Attendees: Aisha, Ben, Chong", "0:2": corrected_table})
    return Fixture("T20", "Corrected document", job, text=["Meeting Minutes", "Attendees: Aisha, Ben, Chong"],
                   headings=["Meeting Minutes"], tables=[[["Action", "Owner"], ["Book venue", "Chong"]]],
                   absent=["Minuts", "Atendees"])


def t21() -> Fixture:
    job = job_of([page(0, [])], name="blank-page.pdf")
    return Fixture("T21", "Empty document", job)


def t22(pages: int = 50) -> Fixture:
    out = []
    for n in range(pages):
        elements = [el("Section-header", f"Part {n + 1}")]
        elements += [el("Text", f"Page {n + 1}, paragraph {k + 1}: " + "The committee reviewed the figures and "
                                                                       "agreed the next steps. " * 3,
                        (0.1, 0, 0.9, 0.07)) for k in range(6)]
        if n % 5 == 0:
            elements.append(el("Table", tabular([["Metric", "Value"], ["Visitors", f"{1000 + n}"],
                                                 ["Sales", f"{n * 12.5:,.2f}"]]), (0.1, 0, 0.9, 0.1)))
        out.append(page(n, elements))
    job = job_of(out, name="large-report.pdf")
    return Fixture("T22", "Large document", job, text=["Page 1, paragraph 1:", f"Page {pages}, paragraph 6:"],
                   check_tables=False)


def t23() -> Fixture:
    elements = []
    for n in range(8):
        elements.append(picture(n, description=f"Photo {n + 1} of the site visit." if n % 2 == 0 else "",
                                bbox=(0.1, 0, 0.9, 0.08)))
        elements.append(el("Caption", f"Photo {n + 1}: site visit, area {chr(65 + n)}"))
    job = job_of([page(0, elements[:8]), page(1, elements[8:])], name="site-visit-photos.pdf")
    sizes = {f"p{n}": (2400, 1600) if n < 2 else (1200, 800) for n in range(8)}
    return Fixture("T23", "Image-heavy document", job, crops=crops_for(job, **sizes),
                   text=["Photo 1: site visit, area A", "Photo 8: site visit, area H"], pictures=8)


INJECTION_CELLS = [["Field", "Value"], ["Formula", "=HYPERLINK(\"http://evil.example\",\"click\")"],
                   ["Plus", "+SUM(A1:A9)"], ["Minus", "-2+3"], ["At", "@cmd|' /C calc'!A0"],
                   ["Tab", "=1+1"], ["Number", "-45.00"]]  # a leading tab is trimmed by the table reader


def t24() -> Fixture:
    elements = [el("Title", "<script>alert('title')</script> Security test"),
                el("Text", "<img src=x onerror=alert(1)> <a href=\"javascript:alert(2)\">link</a> & < > \" '",
                   (0.1, 0, 0.9, 0.04)),
                el("Text", r"LaTeX: \input{/etc/passwd} \write18{rm -rf /} \immediate\openout % $ # _ { } ~ ^",
                   (0.1, 0, 0.9, 0.04)),
                el("Text", "Markdown: [click](javascript:alert(3)) | pipe | ![x](http://evil.example/t.png)",
                   (0.1, 0, 0.9, 0.04)),
                el("Table", tabular(INJECTION_CELLS), (0.1, 0, 0.9, 0.15)),
                el("Formula", r"\(\input{secret}\href{http://evil.example}{x} + \frac{1}{2}\)")]
    job = job_of([page(0, elements)], name="../../etc/passwd <script>.pdf")
    return Fixture("T24", "Security test document", job, text=["Security test"], tables=[INJECTION_CELLS])


BUILDERS: list[Callable[[], Fixture]] = [t01, t02, t03, t04, t05, t06, t07, t08, t09, t10, t11, t12, t13, t14, t15,
                                         t16, t17, t18, t19, t20, t21, t22, t23, t24]


def all_fixtures() -> list[Fixture]:
    return [build() for build in BUILDERS]


def fixture(fixture_id: str) -> Fixture:
    return next(f for f in all_fixtures() if f.id == fixture_id)
