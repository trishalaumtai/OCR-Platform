"""Searchable PDF: the original pages with an invisible, selectable text layer taken from the
reviewed OCR result.

- PDF uploads: every original page is kept as it is (cloned with pypdf, not re-rendered). Pages the
  OCR read from the PDF's own text layer (``text_layer_available``) get nothing, so search hits are
  not doubled. Other pages get the text layer drawn with reportlab and merged on top. The OCR boxes
  are fractions of the page *as displayed*, so the layer is mapped through the page's CropBox
  origin and its ``/Rotate`` (0/90/180/270) into the page's own coordinates.
- Image uploads (PNG, JPEG, BMP, WebP, TIFF including multi-page TIFF): one page per image frame,
  sized from the image's own DPI (96 when the file has none). JPEGs are embedded as they are (no
  recompression); other images are embedded losslessly.
- Text is placed inside each element's box. The OCR service gives one box per block (no word or
  line geometry), so lines are spread evenly across the box height (a long paragraph without line
  breaks is wrapped into an estimated number of lines) and each line is stretched to the box width.
  Search and copy work; selecting a single word highlights an approximate area. Elements without a
  usable box are skipped. Render mode 3 (invisible) is the standard way OCR text layers are written.
- Font: reportlab's bundled Bitstream Vera Sans (embedded as a subset with a ToUnicode map). It
  covers Latin-1 -- English and Malay including accents -- plus typographic quotes/dashes, several
  Central European letters and the maths symbols the readable formulas use (− ± √ ∑ ∞ ≤ ≥ ≠ ≈ ...),
  which the PDF standard Helvetica/WinAnsi cannot. Other characters are simplified (accents
  removed) or written as "?". If Vera cannot be loaded, Helvetica/WinAnsi is used.
"""

from __future__ import annotations

import io
import math
import os
from pathlib import Path
from typing import Any, Callable, Mapping

from .common import (
    ExportUnavailable,
    clean_text,
    element_text,
    formula_to_readable,
    parse_latex_table,
    simplify_to,
    usable_bbox,
)

IMAGE_FORMATS = frozenset({"png", "jpeg", "bmp", "webp", "tiff"})
SOURCE_FORMATS = IMAGE_FORMATS | {"pdf"}
_FONT_NAME = "OCRLayerVera"


# ── Text for the layer ──────────────────────────────────────────────────────


def element_layer_text(element: Mapping[str, Any]) -> str:
    """The text an element contributes (tables as rows, formulas readable; for pictures only the
    text inside the image -- generated descriptions are not on the page)."""
    text = element_text(element)
    kind = element.get("type")
    if kind == "Table":
        parsed = parse_latex_table(text)
        return "\n".join("  ".join(c for c in row if c) for row in parsed.rows) if parsed else text
    if kind == "Formula":
        return formula_to_readable(text) if text.strip() else ""
    return text


def positioned_elements(page: Mapping[str, Any]) -> list[tuple[tuple[float, float, float, float], str]]:
    out = []
    for element in page.get("elements") or []:
        box = usable_bbox(element.get("bbox"))
        text = element_layer_text(element).strip()
        if box and text:
            out.append((box, text))
    return out


# ── Fonts ───────────────────────────────────────────────────────────────────


class _Font:
    def __init__(self) -> None:
        from reportlab.pdfbase import pdfmetrics

        self._metrics = pdfmetrics
        self.name = "Helvetica"
        self.supported: Callable[[str], bool] = _winansi
        try:
            import reportlab
            from reportlab.pdfbase.ttfonts import TTFont

            path = os.path.join(os.path.dirname(reportlab.__file__), "fonts", "Vera.ttf")
            if _FONT_NAME not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(_FONT_NAME, path))
            font = pdfmetrics.getFont(_FONT_NAME)
            glyphs = set(font.face.charToGlyph)
            self.name = _FONT_NAME
            self.supported = lambda ch: ord(ch) in glyphs and ord(ch) >= 32
        except Exception:  # noqa: BLE001 - fall back to the standard font
            pass

    def width(self, text: str, size: float) -> float:
        return self._metrics.stringWidth(text, self.name, size)


def _winansi(ch: str) -> bool:
    if ord(ch) < 32:
        return False
    try:
        ch.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


# ── Layout ──────────────────────────────────────────────────────────────────


def _wrap(text: str, font: _Font, box_w: float, box_h: float) -> list[str]:
    lines = [" ".join(line.split()) for line in text.split("\n")]
    lines = [line for line in lines if line]
    if not lines:
        return []
    total = sum(font.width(line, 1) for line in lines)
    estimate = math.sqrt(max(total, 1e-6) * box_h * 0.8 / max(box_w, 1e-6))
    target = int(round(estimate))
    target = max(1, min(target, int(box_h // 2) or 1))
    if target <= len(lines):
        return lines
    words = " ".join(lines).split(" ")
    target = min(target, len(words))
    per_line = total / target
    wrapped: list[str] = []
    current: list[str] = []
    width = 0.0
    space = font.width(" ", 1)
    for word in words:
        w = font.width(word, 1)
        if current and width + space + w > per_line * 1.05 and len(wrapped) < target - 1:
            wrapped.append(" ".join(current))
            current, width = [word], w
        else:
            width += (space if current else 0) + w
            current.append(word)
    if current:
        wrapped.append(" ".join(current))
    return wrapped


def _draw_page_layer(canvas, font: _Font, page: Mapping[str, Any], disp_w: float, disp_h: float) -> int:
    """Draws the invisible text for one OCR page in display coordinates (origin bottom-left)."""
    drawn = 0
    for (xmin, ymin, xmax, ymax), raw in positioned_elements(page):
        text = simplify_to(raw, font.supported)
        box_w, box_h = (xmax - xmin) * disp_w, (ymax - ymin) * disp_h
        left, top = xmin * disp_w, (1 - ymin) * disp_h
        lines = _wrap(text, font, box_w, box_h)
        if not lines:
            continue
        line_h = box_h / len(lines)
        size = max(0.5, min(line_h * 0.8, 72.0))
        for i, line in enumerate(lines):
            natural = font.width(line, size)
            t = canvas.beginText()
            t.setTextRenderMode(3)  # invisible: searchable and selectable, never painted
            t.setFont(font.name, size)
            if natural > 0:
                t.setHorizScale(max(1.0, min(box_w / natural * 100, 1000.0)))
            t.setTextOrigin(left, top - line_h * (i + 1) + line_h * 0.2)
            t.textOut(line)
            canvas.drawText(t)
        drawn += 1
    return drawn


def _display_transform(rotate: int, x0: float, y0: float, w: float, h: float) -> tuple:
    """Matrix from display coordinates (the visible page, origin bottom-left) to the page's user
    space, for a CropBox at (x0, y0) of size w x h shown rotated clockwise by ``rotate``."""
    if rotate == 90:
        return (0, 1, -1, 0, x0 + w, y0)
    if rotate == 180:
        return (-1, 0, 0, -1, x0 + w, y0 + h)
    if rotate == 270:
        return (0, -1, 1, 0, x0, y0 + h)
    return (1, 0, 0, 1, x0, y0)


# ── Sources ─────────────────────────────────────────────────────────────────


def _ocr_pages(result: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    return {p.get("page_number"): p for p in result.get("pages") or [] if isinstance(p.get("page_number"), int)}


def _from_pdf(path: Path, result: Mapping[str, Any], out) -> None:
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen.canvas import Canvas

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExportUnavailable("unsupported_source")
        writer = PdfWriter(clone_from=reader)
    except ExportUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - unreadable or encrypted PDF
        raise ExportUnavailable("unsupported_source") from exc

    font = _Font()
    ocr_pages = _ocr_pages(result)
    overlay_buffer = io.BytesIO()
    canvas = Canvas(overlay_buffer, pageCompression=1)
    canvas.setCreator("OCR Platform")
    targets: list[int] = []
    for index, page in enumerate(writer.pages):
        ocr_page = ocr_pages.get(index)
        if not ocr_page or ocr_page.get("text_layer_available") or not positioned_elements(ocr_page):
            continue
        box = page.cropbox
        x0, x1 = sorted((float(box.left), float(box.right)))
        y0, y1 = sorted((float(box.bottom), float(box.top)))
        w, h = x1 - x0, y1 - y0
        rotate = (page.rotation or 0) % 360
        rotate = rotate if rotate in (0, 90, 180, 270) else 0
        disp_w, disp_h = (h, w) if rotate in (90, 270) else (w, h)
        canvas.setPageSize((max(x1, 1), max(y1, 1)))
        canvas.saveState()
        canvas.transform(*_display_transform(rotate, x0, y0, w, h))
        _draw_page_layer(canvas, font, ocr_page, disp_w, disp_h)
        canvas.restoreState()
        canvas.showPage()
        targets.append(index)
    if targets:
        canvas.save()
        overlay = PdfReader(io.BytesIO(overlay_buffer.getvalue()))
        for overlay_page, index in zip(overlay.pages, targets):
            writer.pages[index].merge_page(overlay_page, over=True)
    writer.write(out)


def _frames(path: Path):
    """Yields (frame image, dpi, raw JPEG bytes or None) for each frame of an image file."""
    from PIL import Image, ImageSequence

    with Image.open(path) as image:
        fmt = image.format
        if fmt == "JPEG":
            image.load()
            yield image, _dpi(image), path.read_bytes()
            return
        for frame in ImageSequence.Iterator(image):
            frame.load()
            yield frame.copy(), _dpi(frame), None
            if fmt != "TIFF":
                break  # animated WebP/PNG: the OCR reads the first frame only


def _dpi(image) -> tuple[float, float]:
    dpi = image.info.get("dpi")
    try:
        # BMP and some TIFFs store pixels per metre/cm: 96 dpi reads back as 96.012.
        x, y = (round(v) if abs(v - round(v)) < 0.05 else v for v in (float(dpi[0]), float(dpi[1])))
        if 10 <= x <= 10000 and 10 <= y <= 10000:
            return x, y
    except (TypeError, ValueError, IndexError):
        pass
    return 96.0, 96.0


def _drawable(frame):
    from PIL import Image

    mode = frame.mode
    if mode in ("RGB", "L", "CMYK"):
        return frame
    if mode.startswith("I;16") or mode in ("I", "F"):
        return frame.convert("I").point(lambda v: v * (1 / 256)).convert("L")
    if mode == "P":
        frame = frame.convert("RGBA")
        mode = "RGBA"
    if mode in ("RGBA", "LA", "PA") or "A" in frame.getbands():
        rgba = frame.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return frame.convert("RGB")


def _from_image(path: Path, result: Mapping[str, Any], out) -> None:
    from reportlab import rl_config
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    # Images as binary streams (JPEGs then stay byte-for-byte as uploaded), not ASCII85 text,
    # which would make them a quarter larger. This module is the only reportlab user here.
    rl_config.useA85 = 0
    font = _Font()
    ocr_pages = _ocr_pages(result)
    canvas = Canvas(out, pageCompression=1)
    canvas.setCreator("OCR Platform")
    count = 0
    try:
        for index, (frame, (dpi_x, dpi_y), jpeg) in enumerate(_frames(path)):
            width = frame.width * 72.0 / dpi_x
            height = frame.height * 72.0 / dpi_y
            canvas.setPageSize((width, height))
            reader = ImageReader(io.BytesIO(jpeg)) if jpeg else ImageReader(_drawable(frame))
            canvas.drawImage(reader, 0, 0, width, height)
            ocr_page = ocr_pages.get(index)
            if ocr_page:
                _draw_page_layer(canvas, font, ocr_page, width, height)
            canvas.showPage()
            count += 1
    except ExportUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - unreadable image
        raise ExportUnavailable("unsupported_source") from exc
    if count == 0:
        raise ExportUnavailable("unsupported_source")
    canvas.save()


def write_pdf(source_format: str, path: Path | None, result: Mapping[str, Any], out) -> None:
    if source_format not in SOURCE_FORMATS:
        raise ExportUnavailable("unsupported_source")
    if path is None or not Path(path).is_file():
        raise ExportUnavailable("original_missing")
    if source_format == "pdf":
        _from_pdf(Path(path), result, out)
    else:
        # Build in memory first, so a failure never leaves a half-written file in ``out``.
        buffer = io.BytesIO()
        _from_image(Path(path), result, buffer)
        out.write(buffer.getvalue())


def pdf_reason(job: Mapping[str, Any], result: Mapping[str, Any], original_available: bool) -> str | None:
    file = job.get("file") if isinstance(job.get("file"), Mapping) else {}
    fmt = clean_text(file.get("detected_format")).lower()
    if fmt not in SOURCE_FORMATS:
        return "unsupported_source"
    if not original_available:
        return "original_missing"
    pages = list(result.get("pages") or [])
    if fmt == "pdf" and any(p.get("text_layer_available") for p in pages):
        return None  # already (partly) searchable: the original pages are kept
    if not any(element_layer_text(e).strip() for p in pages for e in p.get("elements") or []):
        return "no_text"
    if not any(positioned_elements(p) for p in pages):
        return "no_positions"
    return None
