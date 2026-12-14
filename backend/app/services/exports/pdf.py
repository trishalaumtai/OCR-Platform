"""Searchable PDF: the original pages with an invisible, selectable text layer taken from the
reviewed OCR result (corrections included; the page's appearance never changes).

- PDF uploads: every original page is kept as it is (cloned with pypdf: page size, CropBox,
  ``/Rotate``, images, fonts, annotations and links are not re-rendered or recompressed). The text
  layer is a *new* content stream appended to the page (the original streams are only wrapped in
  ``q``/``Q`` so their graphics state cannot leak into the layer); the original stream bytes are
  untouched. The OCR boxes are fractions of the page *as displayed*, so the layer is mapped
  through the page's CropBox origin and its ``/Rotate`` (0/90/180/270) into the page's own
  coordinates.
- No duplicate text: a page gets no layer when the OCR read it from the PDF's own text layer
  (``text_layer_available``), or when the page already holds extractable text that matches most
  of the OCR words (a valid text layer the OCR did not use). Other pages, including pages with an
  unrelated or partial text layer, get the layer.
- Image uploads (PNG, JPEG, BMP, WebP, TIFF including multi-page TIFF): one page per image frame,
  sized from the image's own DPI (96 when the file has none), so the image is shown at its pixel
  size. JPEGs are embedded byte for byte (no recompression); other images are embedded losslessly
  (Flate, 8 bits per channel; transparency is flattened onto white, 16-bit images become 8-bit).
  JPEG EXIF orientation is not applied (the stored pixels are shown as they are).
- Placement: the OCR service gives one box per block (no word or line geometry), so lines are
  spread evenly across the box height (a long paragraph without line breaks is wrapped into an
  estimated number of lines; text without spaces, such as Chinese, is broken between characters)
  and each line is scaled horizontally (``Tz``) to the box width. Search hits and selections land
  inside the block's box; a single word is highlighted at an approximate position within its line.
  Elements without a usable box are left out of the layer (there is no place to put them that
  would not mislead a search). Render mode 3 (invisible) is the standard way OCR layers are written.
- Font: a tiny embedded "glyph-less" TrueType font (no visible glyphs; the text is never painted)
  used as a ``Type0``/``Identity-H`` font whose character codes are the Unicode code points, with a
  ``ToUnicode`` map. So *every* Unicode character -- Latin, Malay, accents, maths symbols, Chinese,
  Tamil, Arabic... -- is searchable and copies out as written; nothing is replaced with "?".
  Characters outside the Basic Multilingual Plane (emoji, rare CJK) use spare codes mapped in the
  ``ToUnicode`` map. Glyph widths approximate Helvetica for Latin-1 and full width for CJK, so
  selections within a line are roughly proportional. Right-to-left scripts are written in logical
  order (search works; a viewer's selection order may differ).
"""

from __future__ import annotations

import io
import math
import re
import struct
import unicodedata
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from .common import (
    ExportUnavailable,
    clean_text,
    element_text,
    formula_to_readable,
    parse_latex_table,
    usable_bbox,
)

IMAGE_FORMATS = frozenset({"png", "jpeg", "jpg", "bmp", "webp", "tiff"})
SOURCE_FORMATS = IMAGE_FORMATS | {"pdf"}
_FONT_KEY = "/OCRText"
# A page whose existing text contains at least this share of the OCR words already has a usable
# text layer: adding ours would double every search hit.
_EXISTING_LAYER_SHARE = 0.6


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


# ── The glyph-less font ─────────────────────────────────────────────────────


@lru_cache(maxsize=1)
def _glyphless_ttf() -> bytes:
    """A minimal valid TrueType font: an empty .notdef and one box glyph every code maps to. It
    only exists so the invisible text has an embedded font; nothing is ever drawn with it."""

    def pad(data: bytes) -> bytes:
        return data + b"\0" * (-len(data) % 4)

    def checksum(data: bytes) -> int:
        data = pad(data)
        return sum(struct.unpack(f">{len(data) // 4}I", data)) & 0xFFFFFFFF

    names = [(1, "OCR Text Layer"), (2, "Regular"), (4, "OCR Text Layer"), (6, "OCRTextLayer")]
    records, strings = b"", b""
    for name_id, value in names:
        encoded = value.encode("utf-16-be")
        records += struct.pack(">HHHHHH", 3, 1, 0x409, name_id, len(encoded), len(strings))
        strings += encoded
    tables = {
        "OS/2": struct.pack(">HhHHH" + "h" * 11 + "10s4I4sHHHhhhHH", 0, 500, 400, 5, 0,
                            650, 600, 0, 75, 650, 600, 0, 350, 50, 250, 0, b"\0" * 10, 0, 0, 0, 0,
                            b"NONE", 0x40, 0x20, 0xFFFF, 800, -200, 0, 800, 200),
        "cmap": struct.pack(">HHHHI" + "H" * 12, 0, 1, 3, 1, 12, 4, 24, 0, 2, 2, 0, 0, 0xFFFF, 0, 0xFFFF, 1, 0),
        # Glyph 1 is a plain box (0,-200)-(500,800). It is never painted (render mode 3), but
        # viewers need a glyph with an extent: pdfium drops text on 90/270-degree pages otherwise.
        "glyf": struct.pack(">hhhhhHH4B4h4hH", 1, 0, -200, 500, 800, 3, 0, 1, 1, 1, 1,
                            0, 0, 500, 0, -200, 1000, 0, -1000, 0),
        "head": struct.pack(">IIIIHHqqhhhhHHhhh", 0x00010000, 0x00010000, 0, 0x5F0F3CF5, 0x000B, 1000, 3786912000, 3786912000,
                            0, -200, 1000, 800, 0, 3, 2, 0, 0),
        "hhea": struct.pack(">IhhhHhhhhhhhhhhhH", 0x00010000, 800, -200, 0, 500, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 2),
        "hmtx": struct.pack(">HhHh", 500, 0, 500, 0),
        "loca": struct.pack(">HHH", 0, 0, 18),
        "maxp": struct.pack(">I" + "H" * 14, 0x00010000, 2, 4, 1, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0),
        "name": struct.pack(">HHH", 0, len(names), 6 + 12 * len(names)) + records + strings,
        "post": struct.pack(">IIhhIIIII", 0x00030000, 0, -100, 50, 0, 0, 0, 0, 0),
    }
    tags = sorted(tables)
    count = len(tags)
    power = 2 ** int(math.log2(count))
    header = struct.pack(">IHHHH", 0x00010000, count, power * 16, int(math.log2(power)), count * 16 - power * 16)
    offset = len(header) + 16 * count
    directory, body = b"", b""
    for tag in tags:
        data = tables[tag]
        directory += struct.pack(">4sIII", tag.encode("ascii"), checksum(data), offset + len(body), len(data))
        body += pad(data)
    font = bytearray(header + directory + body)
    adjustment = (0xB1B0AFBA - checksum(bytes(font))) & 0xFFFFFFFF
    head_at = offset + sum(len(pad(tables[t])) for t in tags[: tags.index("head")])
    font[head_at + 8 : head_at + 12] = struct.pack(">I", adjustment)
    return bytes(font)


@lru_cache(maxsize=4096)
def _char_width(ch: str) -> int:
    """Advance width in 1/1000 em: Helvetica's for Latin-1, full width for CJK, 0 for marks."""
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1000
    try:
        ch.encode("cp1252")
    except UnicodeEncodeError:
        return 556
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return max(1, round(stringWidth(ch, "Helvetica", 1000)))


class _LayerFont:
    """The document's text-layer font: character codes are Unicode code points (2 bytes), with
    spare codes (the surrogate block, never a character) for characters beyond U+FFFF."""

    def __init__(self) -> None:
        self.used: dict[int, int] = {}  # code -> width
        self.astral: dict[str, int] = {}  # character beyond U+FFFF -> its code

    def code(self, ch: str) -> int | None:
        point = ord(ch)
        if point < 0x20 or 0xD800 <= point <= 0xDFFF:
            return None
        if point > 0xFFFF:
            if ch not in self.astral:
                if len(self.astral) >= 0x800:
                    return None
                self.astral[ch] = 0xD800 + len(self.astral)
            point = self.astral[ch]
        self.used.setdefault(point, _char_width(ch))
        return point

    @staticmethod
    def width(text: str, size: float) -> float:
        return sum(_char_width(ch) for ch in text) * size / 1000.0

    def encode(self, text: str) -> str:
        codes = (self.code(ch) for ch in text)
        return "".join(f"{c:04X}" for c in codes if c is not None)

    def build(self, writer):
        """Adds the font objects to ``writer``; returns the Type0 font's reference."""
        from pypdf.generic import (
            ArrayObject,
            DecodedStreamObject,
            DictionaryObject,
            NameObject,
            NumberObject,
            TextStringObject,
        )

        def stream(data: bytes, **extra):
            obj = DecodedStreamObject()
            obj.set_data(data)
            obj = obj.flate_encode()
            for key, value in extra.items():
                obj[NameObject("/" + key)] = value
            return writer._add_object(obj)

        font_file = _glyphless_ttf()
        descriptor = DictionaryObject({
            NameObject("/Type"): NameObject("/FontDescriptor"),
            NameObject("/FontName"): NameObject("/OCRTextLayer"),
            NameObject("/Flags"): NumberObject(4),
            NameObject("/FontBBox"): ArrayObject([NumberObject(v) for v in (0, -200, 1000, 800)]),
            NameObject("/ItalicAngle"): NumberObject(0),
            NameObject("/Ascent"): NumberObject(800),
            NameObject("/Descent"): NumberObject(-200),
            NameObject("/CapHeight"): NumberObject(700),
            NameObject("/StemV"): NumberObject(80),
            NameObject("/FontFile2"): stream(font_file, Length1=NumberObject(len(font_file))),
        })
        widths = ArrayObject()
        run: list[int] = []
        start = None
        for code in sorted(self.used):
            if start is not None and code == start + len(run):
                run.append(self.used[code])
                continue
            if run:
                widths += [NumberObject(start), ArrayObject([NumberObject(w) for w in run])]
            start, run = code, [self.used[code]]
        if run:
            widths += [NumberObject(start), ArrayObject([NumberObject(w) for w in run])]
        descendant = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/CIDFontType2"),
            NameObject("/BaseFont"): NameObject("/OCRTextLayer"),
            NameObject("/CIDSystemInfo"): DictionaryObject({
                NameObject("/Registry"): TextStringObject("Adobe"),
                NameObject("/Ordering"): TextStringObject("Identity"),
                NameObject("/Supplement"): NumberObject(0),
            }),
            NameObject("/FontDescriptor"): writer._add_object(descriptor),
            NameObject("/DW"): NumberObject(500),
            NameObject("/W"): widths,
            # Every code is drawn with glyph 1 (empty): 65536 big-endian 0x0001 entries.
            NameObject("/CIDToGIDMap"): stream(b"\x00\x01" * 65536),
        })
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type0"),
            NameObject("/BaseFont"): NameObject("/OCRTextLayer"),
            NameObject("/Encoding"): NameObject("/Identity-H"),
            NameObject("/DescendantFonts"): ArrayObject([writer._add_object(descendant)]),
            NameObject("/ToUnicode"): stream(self._to_unicode()),
        })
        return writer._add_object(font)

    def _to_unicode(self) -> bytes:
        ranges = sorted({code >> 8 for code in self.used if not 0xD8 <= code >> 8 <= 0xDF})
        lines = [
            "/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
            "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
            "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange",
        ]
        for i in range(0, len(ranges), 100):
            chunk = ranges[i : i + 100]
            lines.append(f"{len(chunk)} beginbfrange")
            lines += [f"<{high:02X}00> <{high:02X}FF> <{high:02X}00>" for high in chunk]
            lines.append("endbfrange")
        astral = sorted(self.astral.items(), key=lambda item: item[1])
        for i in range(0, len(astral), 100):
            chunk = astral[i : i + 100]
            lines.append(f"{len(chunk)} beginbfchar")
            lines += [f"<{code:04X}> <{ch.encode('utf-16-be').hex().upper()}>" for ch, code in chunk]
            lines.append("endbfchar")
        lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
        return "\n".join(lines).encode("ascii")


# ── Layout ──────────────────────────────────────────────────────────────────


def _num(value: float) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _wrap(text: str, box_w: float, box_h: float) -> list[str]:
    """The element's lines: its own line breaks, and long lines wrapped to an estimated count that
    fits the box's shape (lines about as tall as their text is wide per character suggests)."""
    lines = [" ".join(line.split()) for line in text.split("\n")]
    lines = [line for line in lines if line]
    if not lines:
        return []
    width = _LayerFont.width
    total = sum(width(line, 1) for line in lines)
    estimate = math.sqrt(max(total, 1e-6) * box_h * 0.8 / max(box_w, 1e-6))
    target = max(1, min(int(round(estimate)), int(box_h // 2) or 1))
    if target <= len(lines):
        return lines
    per_line = total / target
    # Words; a "word" wider than a line (text without spaces: Chinese, long numbers) is split.
    words: list[str] = []
    for word in " ".join(lines).split(" "):
        while width(word, 1) > per_line * 1.05 and len(word) > 1:
            cut = 1
            while cut < len(word) and width(word[: cut + 1], 1) <= per_line:
                cut += 1
            words.append(word[:cut])
            word = word[cut:]
        words.append(word)
    space = width(" ", 1)
    wrapped: list[str] = []
    current = ""
    current_w = 0.0
    for word in words:
        w = width(word, 1)
        if current and current_w + space + w > per_line * 1.05 and len(wrapped) < target - 1:
            wrapped.append(current)
            current, current_w = word, w
        elif current:
            current, current_w = f"{current} {word}", current_w + space + w
        else:
            current, current_w = word, w
    if current:
        wrapped.append(current)
    return wrapped


def _page_ops(font: _LayerFont, page: Mapping[str, Any], disp_w: float, disp_h: float) -> list[str]:
    """Text operators for one OCR page in display coordinates (origin bottom-left)."""
    ops: list[str] = []
    for (xmin, ymin, xmax, ymax), raw in positioned_elements(page):
        box_w, box_h = (xmax - xmin) * disp_w, (ymax - ymin) * disp_h
        left, top = xmin * disp_w, (1 - ymin) * disp_h
        lines = _wrap(raw, box_w, box_h)
        if not lines:
            continue
        line_h = box_h / len(lines)
        size = max(0.5, line_h)  # ascent 0.8 + descent 0.2 = the line's height
        for i, line in enumerate(lines):
            encoded = font.encode(line)
            natural = font.width(line, size)
            if not encoded or natural <= 0:
                continue
            scale = min(max(box_w / natural * 100, 0.01), 10000.0)
            baseline = top - line_h * (i + 1) + line_h * 0.2
            ops.append(
                f"/{_FONT_KEY[1:]} {_num(size)} Tf {_num(scale)} Tz "
                f"1 0 0 1 {_num(left)} {_num(baseline)} Tm <{encoded}> Tj"
            )
    return ops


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


# ── Adding the layer to pages ───────────────────────────────────────────────


def _inherited(page, key: str):
    node = page
    for _ in range(64):  # the page tree is shallow; never loop on a malformed /Parent cycle
        if node is None:
            return None
        if key in node:
            return node[key].get_object()
        parent = node.get("/Parent")
        node = parent.get_object() if parent is not None else None
    return None


def _layer_stream(page, ocr_page: Mapping[str, Any], font: _LayerFont) -> bytes | None:
    box = page.cropbox
    x0, x1 = sorted((float(box.left), float(box.right)))
    y0, y1 = sorted((float(box.bottom), float(box.top)))
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return None
    rotate = (page.rotation or 0) % 360
    rotate = rotate if rotate in (0, 90, 180, 270) else 0
    disp_w, disp_h = (h, w) if rotate in (90, 270) else (w, h)
    ops = _page_ops(font, ocr_page, disp_w, disp_h)
    if not ops:
        return None
    matrix = " ".join(_num(v) for v in _display_transform(rotate, x0, y0, w, h))
    return ("q\n" + matrix + " cm\nBT\n3 Tr\n" + "\n".join(ops) + "\nET\nQ\n").encode("ascii")


def _attach(writer, page, layer: bytes, font_ref, wrappers) -> None:
    """Appends ``layer`` to the page's content (original streams kept byte for byte, wrapped in
    q/Q) and adds the font to a page-level copy of its resources."""
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject

    resources = _inherited(page, "/Resources")
    own = DictionaryObject(resources.items()) if isinstance(resources, DictionaryObject) else DictionaryObject()
    fonts = own.get("/Font")
    fonts = DictionaryObject(fonts.get_object().items()) if fonts is not None else DictionaryObject()
    key = _FONT_KEY
    n = 0
    while key in fonts and fonts[key].get_object() is not font_ref.get_object():
        n += 1
        key = f"{_FONT_KEY}{n}"
    fonts[NameObject(key)] = font_ref
    own[NameObject("/Font")] = fonts
    page[NameObject("/Resources")] = own
    if key != _FONT_KEY:
        layer = layer.replace(f"/{_FONT_KEY[1:]} ".encode(), f"/{key[1:]} ".encode())

    stream = DecodedStreamObject()
    stream.set_data(layer)
    layer_ref = writer._add_object(stream.flate_encode())
    contents = page.get("/Contents")
    if contents is None:
        original = []
    else:
        resolved = contents.get_object()
        original = list(resolved) if isinstance(resolved, ArrayObject) else [contents]
    parts = [wrappers[0], *original, wrappers[1], layer_ref] if original else [layer_ref]
    page[NameObject("/Contents")] = ArrayObject(parts)


def _wrappers(writer):
    from pypdf.generic import DecodedStreamObject

    refs = []
    for data in (b"q\n", b"\nQ\n"):
        stream = DecodedStreamObject()
        stream.set_data(data)
        refs.append(writer._add_object(stream))
    return refs


def _ocr_pages(result: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    return {p.get("page_number"): p for p in result.get("pages") or [] if isinstance(p.get("page_number"), int)}


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"\w+", text.casefold()) if len(w) > 1 or not w.isascii()]


def _has_matching_text(original_page, ocr_page: Mapping[str, Any]) -> bool:
    """True when the original page already holds extractable text agreeing with the OCR."""
    expected = _words(" ".join(text for _box, text in positioned_elements(ocr_page)))
    if not expected:
        return False
    try:
        existing = set(_words(original_page.extract_text() or ""))
    except Exception:  # noqa: BLE001 - an unreadable text layer counts as none
        return False
    if not existing:
        return False
    return sum(1 for w in expected if w in existing) / len(expected) >= _EXISTING_LAYER_SHARE


def _add_layers(writer, result: Mapping[str, Any], originals=None) -> int:
    """Adds the text layer to every page that needs one; returns how many pages got one."""
    font = _LayerFont()
    ocr_pages = _ocr_pages(result)
    pending = []
    for index, page in enumerate(writer.pages):
        ocr_page = ocr_pages.get(index)
        if not ocr_page or ocr_page.get("text_layer_available"):
            continue
        if originals is not None and _has_matching_text(originals[index], ocr_page):
            continue
        layer = _layer_stream(page, ocr_page, font)
        if layer:
            pending.append((page, layer))
    if pending:
        font_ref = font.build(writer)
        wrappers = _wrappers(writer)
        for page, layer in pending:
            _attach(writer, page, layer, font_ref, wrappers)
    return len(pending)


# ── Sources ─────────────────────────────────────────────────────────────────


def _from_pdf(path: Path, result: Mapping[str, Any], out) -> None:
    from pypdf import PdfReader, PdfWriter

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExportUnavailable("unsupported_source")
        writer = PdfWriter(clone_from=reader)
    except ExportUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - unreadable or encrypted PDF
        raise ExportUnavailable("unsupported_source") from exc
    _add_layers(writer, result, originals=reader.pages)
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
    if mode == "1":
        return frame.convert("L")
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


def _image_pages(path: Path, out) -> int:
    """One page per frame, the image filling the page at its own DPI. Returns the page count."""
    from reportlab import rl_config
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    # Images as binary streams (JPEGs then stay byte-for-byte as uploaded), not ASCII85 text,
    # which would make them a quarter larger. This module is the only reportlab user here.
    rl_config.useA85 = 0
    canvas = Canvas(out, pageCompression=1)
    canvas.setCreator("OCR Platform")
    count = 0
    for frame, (dpi_x, dpi_y), jpeg in _frames(path):
        width = frame.width * 72.0 / dpi_x
        height = frame.height * 72.0 / dpi_y
        canvas.setPageSize((width, height))
        reader = ImageReader(io.BytesIO(jpeg)) if jpeg else ImageReader(_drawable(frame))
        canvas.drawImage(reader, 0, 0, width, height)
        canvas.showPage()
        count += 1
    if count:
        canvas.save()
    return count


def _from_image(path: Path, result: Mapping[str, Any], out) -> None:
    from pypdf import PdfReader, PdfWriter

    buffer = io.BytesIO()
    try:
        count = _image_pages(path, buffer)
    except ExportUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - unreadable image
        raise ExportUnavailable("unsupported_source") from exc
    if count == 0:
        raise ExportUnavailable("unsupported_source")
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(buffer.getvalue())))
    _add_layers(writer, result)
    writer.write(out)


def write_pdf(source_format: str, path: Path | None, result: Mapping[str, Any], out) -> None:
    if source_format not in SOURCE_FORMATS:
        raise ExportUnavailable("unsupported_source")
    if path is None or not Path(path).is_file():
        raise ExportUnavailable("original_missing")
    # Built in memory first, so a failure never leaves a half-written file in ``out``.
    buffer = io.BytesIO()
    if source_format == "pdf":
        _from_pdf(Path(path), result, buffer)
    else:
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
