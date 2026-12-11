"""Searchable PDF export: original pages kept, invisible text placed in the right boxes."""

from __future__ import annotations

import io

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject
from reportlab.pdfgen.canvas import Canvas

from app.services.exports import ExportUnavailable, availability

from .test_exports import el, export, job_of, page


def _original_pdf(path):
    """3 pages: (1) CropBox not at the origin, (2) /Rotate 90, (3) has its own text layer."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(400, 500))
    canvas.drawString(100, 300, "ORIGINALONE")
    canvas.showPage()
    canvas.setPageSize((300, 400))
    canvas.drawString(50, 200, "ORIGINALTWO")
    canvas.showPage()
    canvas.setPageSize((300, 400))
    canvas.drawString(50, 200, "ORIGINALTHREE")
    canvas.showPage()
    canvas.save()
    reader = PdfReader(io.BytesIO(buffer.getvalue()))
    writer = PdfWriter()
    for p in reader.pages:
        writer.add_page(p)
    writer.pages[0].cropbox = RectangleObject([50, 60, 350, 460])
    writer.pages[1].rotate(90)
    writer.write(str(path))


def _pdf_job():
    return job_of(
        [
            page(0, [
                el("Title", "Searchable Alpha", bbox=(0.1, 0.1, 0.6, 0.2)),
                el("Text", "Kafé naïve façade", bbox=(0.1, 0.5, 0.9, 0.6)),
                el("Text", "No box here", bbox=None),
            ]),
            page(1, [el("Text", "Rotated Beta", bbox=(0.2, 0.3, 0.7, 0.4))]),
            page(2, [el("Text", "ShouldNotAppear", bbox=(0.1, 0.1, 0.5, 0.2))], text_layer=True),
        ],
        name="scan.pdf",
        fmt="pdf",
    )


def _positions(pdf_page, word):
    """User-space origins of the text runs that contain ``word``."""
    found = []

    def visit(text, cm, tm, _font, _size):
        if word in text:
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            found.append((x, y))

    pdf_page.extract_text(visitor_text=visit)
    return found


def _display_fraction(pdf_page, x, y):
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


def test_pdf_source_keeps_pages_and_adds_text_in_boxes(tmp_path):
    original = tmp_path / "scan.pdf"
    _original_pdf(original)
    job = _pdf_job()
    data, info = export(job, "pdf", original=original)
    assert info.filename == "scan-ocr.pdf" and info.media_type == "application/pdf"

    source = PdfReader(str(original))
    result = PdfReader(io.BytesIO(data))
    assert len(result.pages) == 3
    for before, after in zip(source.pages, result.pages):
        assert list(map(float, after.mediabox)) == list(map(float, before.mediabox))
        assert list(map(float, after.cropbox)) == list(map(float, before.cropbox))
        assert after.rotation == before.rotation
    assert result.pages[1].rotation == 90

    texts = [p.extract_text() for p in result.pages]
    assert "ORIGINALONE" in texts[0] and "Searchable Alpha" in texts[0]
    assert "Kafé naïve façade" in texts[0]
    assert "No box here" not in texts[0]
    assert "ORIGINALTWO" in texts[1] and "Rotated Beta" in texts[1]
    assert "Searchable" not in texts[1]
    assert "ORIGINALTHREE" in texts[2] and "ShouldNotAppear" not in texts[2]

    # The text starts inside its box, on the page as displayed (CropBox origin / rotation honoured).
    for index, word, (xmin, ymin, xmax, ymax) in (
        (0, "Searchable", (0.1, 0.1, 0.6, 0.2)),
        (1, "Rotated", (0.2, 0.3, 0.7, 0.4)),
    ):
        positions = _positions(result.pages[index], word)
        assert positions, word
        fx, fy = _display_fraction(result.pages[index], *positions[0])
        assert xmin - 0.01 <= fx <= xmax and ymin <= fy <= ymax + 0.01, (word, fx, fy)

    # Invisible text: render mode 3 in the added content.
    content = result.pages[0].get_contents().get_data()
    assert b"3 Tr" in content


def test_pdf_unreadable_original(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not really")
    with pytest.raises(ExportUnavailable) as caught:
        export(_pdf_job(), "pdf", original=broken)
    assert caught.value.reason == "unsupported_source"


def _image_bytes(kind, size=(300, 200), frames=1, dpi=None):
    images = [Image.new("RGB", size, (255, 255, 255 - 40 * i)) for i in range(frames)]
    buffer = io.BytesIO()
    kwargs = {"dpi": dpi} if dpi else {}
    if frames > 1:
        images[0].save(buffer, kind, save_all=True, append_images=images[1:], **kwargs)
    else:
        images[0].save(buffer, kind, **kwargs)
    return buffer.getvalue()


@pytest.mark.parametrize(
    "fmt, pillow, suffix",
    [("png", "PNG", "png"), ("jpeg", "JPEG", "jpg"), ("bmp", "BMP", "bmp"), ("webp", "WEBP", "webp"),
     ("tiff", "TIFF", "tif")],
)
def test_image_sources(tmp_path, fmt, pillow, suffix):
    original = tmp_path / f"photo.{suffix}"
    original.write_bytes(_image_bytes(pillow))
    job = job_of([page(0, [el("Text", "Teks gambar", bbox=(0.1, 0.1, 0.9, 0.3))])], name=f"photo.{suffix}", fmt=fmt)
    assert availability(job, original_available=True)["pdf"] is None
    data, info = export(job, "pdf", original=original)
    assert info.filename == "photo-ocr.pdf"
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1
    # No DPI in the file: 96 dpi, one pixel = 0.75 pt.
    assert float(reader.pages[0].mediabox.width) == pytest.approx(225)
    assert float(reader.pages[0].mediabox.height) == pytest.approx(150)
    assert "Teks gambar" in reader.pages[0].extract_text()
    images = reader.pages[0].images
    assert len(images) == 1
    if fmt == "jpeg":
        # Embedded as it is: the original JPEG bytes, no recompression.
        xobject = images[0].indirect_reference.get_object()
        assert xobject["/Filter"] in ("/DCTDecode", ["/DCTDecode"])
        assert xobject._data == original.read_bytes()


def test_multipage_tiff_with_dpi(tmp_path):
    original = tmp_path / "fax.tiff"
    original.write_bytes(_image_bytes("TIFF", size=(300, 600), frames=2, dpi=(150, 150)))
    job = job_of(
        [page(0, [el("Text", "Halaman satu", bbox=(0.1, 0.1, 0.9, 0.2))]),
         page(1, [el("Text", "Halaman dua", bbox=(0.1, 0.1, 0.9, 0.2))])],
        name="fax.tiff", fmt="tiff",
    )
    reader = PdfReader(io.BytesIO(export(job, "pdf", original=original)[0]))
    assert len(reader.pages) == 2
    assert float(reader.pages[0].mediabox.width) == pytest.approx(144)  # 300 px at 150 dpi
    assert float(reader.pages[0].mediabox.height) == pytest.approx(288)
    assert "Halaman satu" in reader.pages[0].extract_text() and "dua" not in reader.pages[0].extract_text()
    assert "Halaman dua" in reader.pages[1].extract_text()


def test_pdf_availability_reasons(tmp_path):
    job = _pdf_job()
    assert availability(job, original_available=True)["pdf"] is None
    assert availability(job, original_available=False)["pdf"] == "original_missing"
    with pytest.raises(ExportUnavailable) as caught:
        export(job, "pdf", original=tmp_path / "gone.pdf")
    assert caught.value.reason == "original_missing"
    odd = job_of([page(0, [el("Text", "x")])], fmt="docx")
    assert availability(odd, original_available=True)["pdf"] == "unsupported_source"
    unplaced = job_of([page(0, [el("Text", "x", bbox=(0.5, 0.5, 0.5, 0.5))])], fmt="png")
    assert availability(unplaced, original_available=True)["pdf"] == "no_positions"


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_text_position_for_every_rotation(tmp_path, rotation):
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=500)
    writer.pages[0].mediabox = RectangleObject([20, 30, 320, 530])
    writer.pages[0].rotate(rotation)
    original = tmp_path / "r.pdf"
    writer.write(str(original))
    box = (0.15, 0.6, 0.55, 0.7)
    job = job_of([page(0, [el("Text", "Corner √ ∑ − ≤ test", bbox=box)])], name="r.pdf", fmt="pdf")
    result = PdfReader(io.BytesIO(export(job, "pdf", original=original)[0]))
    assert result.pages[0].rotation == rotation
    assert "Corner √ ∑ − ≤ test" in " ".join(result.pages[0].extract_text().split())
    fx, fy = _display_fraction(result.pages[0], *_positions(result.pages[0], "Corner")[0])
    assert box[0] - 0.01 <= fx <= box[2] and box[1] <= fy <= box[3] + 0.01, (fx, fy)
