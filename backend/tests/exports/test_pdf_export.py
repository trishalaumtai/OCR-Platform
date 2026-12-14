"""Searchable PDF over the T01–T24 fixtures, with synthetic originals made here: an image-only
("scanned") PDF drawn from a fixture, PNG and JPEG uploads, a rotated (/Rotate 90) page, a
landscape non-A4 page and a digital PDF that already has a text layer.

Checked with pypdf (structure, extraction, glyph positions) and pdfium (search, character boxes,
rendering: the invisible layer must not change a single pixel)."""

from __future__ import annotations

import copy
import io
import time
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from app.services.exports import ExportUnavailable, availability

from .fixtures import Fixture, el, fixture, job_of, page
from .harness import export, squash

pdfium = pytest.importorskip("pypdfium2")  # test-only dependency (rendering and search)

A4 = (595.28, 841.89)
DPI = 100


# ── Synthetic originals ─────────────────────────────────────────────────────


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow without FreeType
        return ImageFont.load_default()


def scan_image(ocr_page: dict, size_pt=A4, text_of=lambda e: e.get("text") or "") -> Image.Image:
    """A "scanned" page: the elements' text drawn in their boxes, plus some speckle."""
    w, h = round(size_pt[0] * DPI / 72), round(size_pt[1] * DPI / 72)
    image = Image.new("RGB", (w, h), (250, 248, 240))
    draw = ImageDraw.Draw(image)
    for element in ocr_page["elements"]:
        box = element.get("bbox")
        if not box:
            continue
        x0, y0, x1, y1 = box["xmin"] * w, box["ymin"] * h, box["xmax"] * w, box["ymax"] * h
        draw.rectangle([x0, y0, x1, y1], outline=(235, 232, 225))
        size = max(8, min(int((y1 - y0) * 0.6), 28))
        draw.text((x0 + 2, y0 + 1), text_of(element)[:90].split("\n")[0], fill=(30, 30, 30), font=_font(size))
    for i in range(0, w, 37):
        draw.point((i, (i * 7) % h), fill=(120, 120, 120))
    return image


def scanned_pdf(path: Path, job: dict, sizes=None) -> Path:
    """An image-only PDF: one JPEG page per OCR page (no text layer), like a scanner makes."""
    canvas = Canvas(str(path))
    for n, ocr_page in enumerate(job["result"]["pages"]):
        size = (sizes or {}).get(n, A4)
        canvas.setPageSize(size)
        buffer = io.BytesIO()
        scan_image(ocr_page, size).save(buffer, "JPEG", quality=80)
        from reportlab.lib.utils import ImageReader

        canvas.drawImage(ImageReader(io.BytesIO(buffer.getvalue())), 0, 0, *size)
        canvas.showPage()
    canvas.save()
    return path


def digital_pdf(path: Path, job: dict) -> Path:
    """A digitally generated PDF: every element's text is real (extractable) text in its box."""
    canvas = Canvas(str(path), pagesize=A4)
    for ocr_page in job["result"]["pages"]:
        for element in ocr_page["elements"]:
            box = element.get("bbox")
            if box and element.get("text"):
                canvas.setFont("Helvetica", 5)
                canvas.drawString(box["xmin"] * A4[0], (1 - box["ymax"]) * A4[1] + 2, element["text"])
        canvas.showPage()
    canvas.save()
    return path


def pdf_fixture(fid: str) -> Fixture:
    """A fixture whose job says it is a PDF upload (T10/T14 are images)."""
    f = copy.deepcopy(fixture(fid))
    f.job["file"]["detected_format"] = "pdf"
    return f


# ── Readers ─────────────────────────────────────────────────────────────────


def render(data_or_path, index: int, scale=0.4) -> Image.Image:
    doc = pdfium.PdfDocument(data_or_path)
    try:
        return doc[index].render(scale=scale).to_pil().convert("RGB")
    finally:
        doc.close()


def assert_same_pixels(original: Path, data: bytes, pages: int) -> None:
    for i in range(pages):
        before, after = render(str(original), i), render(data, i)
        assert before.size == after.size, f"page {i + 1}: size changed"
        assert ImageChops.difference(before, after).getbbox() is None, f"page {i + 1}: pixels changed"


def display_fraction(pdf_page, x: float, y: float) -> tuple[float, float]:
    """A user-space point -> (x, y) fractions of the page as displayed (y down, like the boxes)."""
    box = pdf_page.cropbox
    x0, y0, w, h = float(box.left), float(box.bottom), float(box.width), float(box.height)
    u, v = x - x0, y - y0
    rotate = pdf_page.rotation % 360
    if rotate == 90:
        dx, dy, dw, dh = v, w - u, h, w
    elif rotate == 180:
        dx, dy, dw, dh = w - u, h - v, w, h
    elif rotate == 270:
        dx, dy, dw, dh = h - v, u, h, w
    else:
        dx, dy, dw, dh = u, v, w, h
    return dx / dw, 1 - dy / dh


def found_box(data: bytes, index: int, word: str) -> tuple[float, float, float, float] | None:
    """Where pdfium's search finds ``word`` on the page, as display fractions (x0, y0, x1, y1)."""
    doc = pdfium.PdfDocument(data)
    try:
        text_page = doc[index].get_textpage()
        match = text_page.search(word, match_case=True).get_next()
        if not match:
            return None
        start, count = match
        points = []
        for k in range(start, start + count):
            left, bottom, right, top = text_page.get_charbox(k, loose=True)
            points += [(left, bottom), (right, top)]
    finally:
        doc.close()
    pdf_page = PdfReader(io.BytesIO(data)).pages[index]
    fractions = [display_fraction(pdf_page, x, y) for x, y in points]
    xs, ys = [f[0] for f in fractions], [f[1] for f in fractions]
    return min(xs), min(ys), max(xs), max(ys)


def pdfium_text(data: bytes, index: int) -> str:
    doc = pdfium.PdfDocument(data)
    try:
        return doc[index].get_textpage().get_text_range()
    finally:
        doc.close()


def inside(found, bbox, tolerance=0.02) -> bool:
    x0, y0, x1, y1 = found
    return (x0 >= bbox["xmin"] - tolerance and x1 <= bbox["xmax"] + tolerance
            and y0 >= bbox["ymin"] - tolerance and y1 <= bbox["ymax"] + tolerance)


# ── Scanned PDFs ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("fid", ["T01", "T02", "T03", "T08", "T13", "T16", "T17", "T18", "T20"])
def test_scanned_pdf_becomes_searchable(tmp_path, fid):
    f = pdf_fixture(fid)
    # The scan shows what the OCR read (before corrections): the page's appearance is the original.
    original = scanned_pdf(tmp_path / "scan.pdf", f.job)
    data, info = export(f, "pdf", original=original)
    assert info.media_type == "application/pdf" and info.filename.endswith("-ocr.pdf")

    source, result = PdfReader(str(original)), PdfReader(io.BytesIO(data))
    assert len(result.pages) == len(source.pages)
    for before, after in zip(source.pages, result.pages):
        assert list(after.mediabox) == list(before.mediabox) and after.rotation == before.rotation
    text = squash(" ".join(p.extract_text() for p in result.pages))
    missing = [t for t in f.text if squash(t) not in text]
    assert not missing, missing
    assert not [t for t in f.absent if t in text], "replaced text in the layer (corrections ignored)"
    for heading in f.headings:
        assert squash(heading) in text
    # pdfium finds the same text, and the page looks exactly as before.
    all_pdfium = squash(" ".join(pdfium_text(data, i) for i in range(len(result.pages))))
    assert not [t for t in f.text if squash(t) not in all_pdfium]
    assert_same_pixels(original, data, len(result.pages))


def test_search_hits_land_in_the_ocr_boxes(tmp_path):
    f = pdf_fixture("T15")  # two columns: a hit in the wrong column would be obvious
    original = scanned_pdf(tmp_path / "scan.pdf", f.job)
    data, _ = export(f, "pdf", original=original)
    checked = 0
    for element in f.job["result"]["pages"][0]["elements"]:
        word = max(element["text"].split(), key=len)  # each element's longest word is unique here
        box = found_box(data, 0, word)
        assert box and inside(box, element["bbox"]), (word, box, element["bbox"])
        checked += 1
    assert checked == 7


def test_layer_lines_are_scaled_to_the_box_width(tmp_path):
    f = pdf_fixture("T01")
    data, _ = export(f, "pdf", original=scanned_pdf(tmp_path / "scan.pdf", f.job))
    title = f.job["result"]["pages"][0]["elements"][0]
    box = found_box(data, 0, "Hall Booking Confirmation")
    assert box and inside(box, title["bbox"])
    width = title["bbox"]["xmax"] - title["bbox"]["xmin"]
    assert box[2] - box[0] == pytest.approx(width, abs=0.03)  # the line spans its box


def test_page_order_kept_in_a_20_page_scan(tmp_path):
    job = job_of([page(n, [el("Title", f"Folio marker {n + 1:02d}"),
                           el("Text", f"Body text of folio {n + 1:02d} with reference REF-{n + 1:04d}.")])
                  for n in range(20)], name="twenty-pages.pdf")
    original = scanned_pdf(tmp_path / "scan20.pdf", job)
    f = Fixture("S20", "20-page scan", job)
    started = time.perf_counter()
    data, _ = export(f, "pdf", original=original)
    elapsed = time.perf_counter() - started
    print(f"\n[measure] searchable PDF, 20-page scan: {elapsed * 1000:.0f} ms, {len(data) / 1024:.0f} KiB "
          f"(original {original.stat().st_size / 1024:.0f} KiB)")
    result = PdfReader(io.BytesIO(data))
    assert len(result.pages) == 20
    for n, p in enumerate(result.pages):
        text = p.extract_text()
        assert f"Folio marker {n + 1:02d}" in text and f"REF-{n + 1:04d}" in text
    assert elapsed < 20


# ── Page geometry: rotation, landscape, crop box ────────────────────────────


def test_rotated_and_landscape_pages(tmp_path):
    letter_landscape = (792.0, 612.0)
    job = job_of([
        page(0, [el("Title", "Portrait page heading", (0.1, 0.05, 0.7, 0.09)),
                 el("Text", "Portrait body sentence here.", (0.1, 0.5, 0.8, 0.54))], stack=False),
        page(1, [el("Title", "Landscape page heading", (0.1, 0.1, 0.6, 0.16)),
                 el("Text", "Landscape body sentence.", (0.55, 0.7, 0.95, 0.76))], stack=False),
        page(2, [el("Title", "Rotated page heading", (0.15, 0.08, 0.75, 0.12)),
                 el("Text", "Rotated body sentence.", (0.2, 0.6, 0.8, 0.64))], stack=False),
    ], name="mixed-geometry.pdf")
    # Page 3 is stored landscape (842 x 595) and shown portrait through /Rotate 90.
    plain = scanned_pdf(tmp_path / "plain.pdf", job, sizes={1: letter_landscape, 2: (A4[1], A4[0])})
    writer = PdfWriter(clone_from=PdfReader(str(plain)))
    writer.pages[2].rotate(90)
    original = tmp_path / "mixed.pdf"
    writer.write(str(original))

    data, _ = export(Fixture("G", "geometry", job), "pdf", original=original)
    source, result = PdfReader(str(original)), PdfReader(io.BytesIO(data))
    for before, after in zip(source.pages, result.pages):
        assert list(after.mediabox) == list(before.mediabox)
        assert list(after.cropbox) == list(before.cropbox)
        assert after.rotation == before.rotation
    assert result.pages[2].rotation == 90
    assert [round(float(result.pages[1].mediabox.width)), round(float(result.pages[1].mediabox.height))] == [792, 612]
    for index, ocr_page in enumerate(job["result"]["pages"]):
        for element in ocr_page["elements"]:
            box = found_box(data, index, element["text"])
            assert box and inside(box, element["bbox"]), (index, element["text"], box)
    assert_same_pixels(original, data, 3)


# ── Unicode ─────────────────────────────────────────────────────────────────


def test_unicode_survives_in_the_text_layer(tmp_path):
    f = pdf_fixture("T18")
    data, _ = export(f, "pdf", original=scanned_pdf(tmp_path / "scan.pdf", f.job))
    pypdf_text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    pdfium_all = pdfium_text(data, 0)
    for expected in ("会议地点：多功能厅", "இடம்: பல்நோக்கு மண்டபம்", "± 2 °C", "m²", "≥ 3:1", "résumé, naïve, Zürich"):
        assert expected in pypdf_text, expected
        assert expected in pdfium_all, expected
    element = f.job["result"]["pages"][0]["elements"][2]
    box = found_box(data, 0, "会议地点")
    assert box and inside(box, element["bbox"])
    # Accents, typographic quotes and symbols (T16) copy out exactly.
    f16 = pdf_fixture("T16")
    text16 = PdfReader(io.BytesIO(export(f16, "pdf", original=scanned_pdf(tmp_path / "s16.pdf", f16.job))[0])).pages[0]
    for expected in f16.text:
        assert expected in text16.extract_text()


def test_characters_beyond_the_basic_plane(tmp_path):
    job = job_of([page(0, [el("Text", "Emoji 🙂 and rare 𠀋 characters", (0.1, 0.1, 0.9, 0.15))])], name="astral.pdf")
    data, _ = export(Fixture("A", "astral", job), "pdf", original=scanned_pdf(tmp_path / "a.pdf", job))
    assert "Emoji 🙂 and rare 𠀋 characters" in PdfReader(io.BytesIO(data)).pages[0].extract_text()


def test_layer_font_is_embedded_with_a_unicode_map(tmp_path):
    f = pdf_fixture("T01")
    data, _ = export(f, "pdf", original=scanned_pdf(tmp_path / "scan.pdf", f.job))
    result = PdfReader(io.BytesIO(data))
    fonts = result.pages[0]["/Resources"]["/Font"]
    font = next(v.get_object() for v in fonts.values() if v.get_object().get("/Subtype") == "/Type0")
    assert font["/Encoding"] == "/Identity-H" and "/ToUnicode" in font
    descendant = font["/DescendantFonts"][0].get_object()
    assert "/FontFile2" in descendant["/FontDescriptor"]  # embedded: no font substitution warnings
    assert b"3 Tr" in result.pages[0].get_contents().get_data()  # invisible


# ── Originals kept untouched ────────────────────────────────────────────────


def _image_streams(reader: PdfReader) -> list[bytes]:
    out = []
    for p in reader.pages:
        xobjects = p["/Resources"].get("/XObject") or {}
        for ref in xobjects.values():
            obj = ref.get_object()
            if obj.get("/Subtype") == "/Image":
                out.append(obj._data)
    return out


def test_original_images_and_content_streams_are_not_rewritten(tmp_path):
    f = pdf_fixture("T02")
    original = scanned_pdf(tmp_path / "scan.pdf", f.job)
    data, _ = export(f, "pdf", original=original)
    source, result = PdfReader(str(original)), PdfReader(io.BytesIO(data))
    assert _image_streams(result) == _image_streams(source)  # same JPEG bytes: no recompression
    for before, after in zip(source.pages, result.pages):
        original_streams = before["/Contents"].get_object()
        original_streams = list(original_streams) if isinstance(original_streams, list) else [before["/Contents"]]
        kept = [s.get_object()._data for s in after["/Contents"].get_object()]
        for stream in original_streams:
            assert stream.get_object()._data in kept  # the page's own drawing, byte for byte


# ── Pages that already have text ────────────────────────────────────────────


def test_text_layer_pages_get_no_duplicate(tmp_path):
    f = pdf_fixture("T01")
    for p in f.job["result"]["pages"]:
        p["text_layer_available"] = True
    original = digital_pdf(tmp_path / "digital.pdf", f.job)
    data, _ = export(f, "pdf", original=original)
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert text.count("HALL-2026-0042") == 1
    assert b"3 Tr" not in PdfReader(io.BytesIO(data)).pages[0].get_contents().get_data()
    assert_same_pixels(original, data, 1)


def test_existing_matching_text_is_not_doubled_even_without_the_flag(tmp_path):
    f = pdf_fixture("T01")  # text_layer_available is false, but the PDF already carries the text
    original = digital_pdf(tmp_path / "digital.pdf", f.job)
    data, _ = export(f, "pdf", original=original)
    assert PdfReader(io.BytesIO(data)).pages[0].extract_text().count("HALL-2026-0042") == 1


def test_mixed_document_only_scanned_pages_get_the_layer(tmp_path):
    job = job_of([
        page(0, [el("Text", "Digital page sentence alpha.", (0.1, 0.1, 0.9, 0.14))], text_layer=True),
        page(1, [el("Text", "Scanned page sentence beta.", (0.1, 0.1, 0.9, 0.14))]),
    ], name="mixed.pdf")
    digital = digital_pdf(tmp_path / "d.pdf", job_of([job["result"]["pages"][0]], name="d.pdf"))
    scanned = scanned_pdf(tmp_path / "s.pdf", job_of([job["result"]["pages"][1]], name="s.pdf"))
    writer = PdfWriter()
    writer.append(str(digital))
    writer.append(str(scanned))
    original = tmp_path / "mixed.pdf"
    writer.write(str(original))
    data, _ = export(Fixture("M", "mixed", job), "pdf", original=original)
    result = PdfReader(io.BytesIO(data))
    assert result.pages[0].extract_text().count("alpha") == 1
    assert "Scanned page sentence beta." in result.pages[1].extract_text()
    assert availability(job, original_available=True)["pdf"] is None


def test_element_without_a_box_is_left_out_of_the_layer(tmp_path):
    job = job_of([page(0, [el("Text", "Placed sentence.", (0.1, 0.1, 0.9, 0.14)),
                           el("Text", "Unplaced sentence.", None)])], name="nobox.pdf")
    data, _ = export(Fixture("N", "no box", job), "pdf", original=scanned_pdf(tmp_path / "n.pdf", job))
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "Placed sentence." in text and "Unplaced" not in text


# ── Image uploads ───────────────────────────────────────────────────────────


def test_png_original_is_wrapped_at_pixel_size_losslessly(tmp_path):
    f = fixture("T10")  # a PNG upload
    image = scan_image(f.job["result"]["pages"][0], size_pt=(480, 640))
    original = tmp_path / "plant.png"
    image.save(original, "PNG", dpi=(150, 150))
    data, _ = export(f, "pdf", original=original)
    result = PdfReader(io.BytesIO(data))
    assert len(result.pages) == 1
    assert float(result.pages[0].mediabox.width) == pytest.approx(image.width * 72 / 150)
    assert float(result.pages[0].mediabox.height) == pytest.approx(image.height * 72 / 150)
    embedded = result.pages[0].images[0].image.convert("RGB")
    assert embedded.size == image.size
    assert ImageChops.difference(embedded, image).getbbox() is None  # every pixel as uploaded
    assert "Figure 1: Parts of a flowering plant" in squash(result.pages[0].extract_text())


def test_jpeg_original_is_embedded_unchanged(tmp_path):
    f = fixture("T14")  # a JPEG receipt
    original = tmp_path / "resit.jpg"
    scan_image(f.job["result"]["pages"][0], size_pt=(300, 520)).save(original, "JPEG", quality=85)
    data, _ = export(f, "pdf", original=original)
    result = PdfReader(io.BytesIO(data))
    xobject = result.pages[0].images[0].indirect_reference.get_object()
    assert xobject._data == original.read_bytes()
    text = result.pages[0].extract_text()
    assert "R-88231" in text and "Terima kasih!" in text
    box = found_box(data, 0, "R-88231")
    element = f.job["result"]["pages"][0]["elements"][1]
    assert box and inside(box, element["bbox"])


def test_no_original_no_pdf():
    f = fixture("T01")
    assert availability(f.job, original_available=False)["pdf"] == "original_missing"
    with pytest.raises(ExportUnavailable) as caught:
        export(f, "pdf", original=None)
    assert caught.value.reason == "original_missing"
