"""How many pages a document will cost, counted by the server before anything reaches the OCR service.

The browser never says how many pages a file has. The rules follow the OCR service's contract
(``ocr-service-main/docs/CONTRACT.md``): a PDF costs its page count, a TIFF one page per frame,
every other image one page. If the count cannot be read reliably (an encrypted or broken PDF, a
looping TIFF) the upload is refused with ``page_count_unknown`` instead of being guessed as one page.

``inspect_document`` also applies the per-document limits before anything is queued: at most
MAX_PAGES_PER_DOCUMENT pages, and for images at most MAX_IMAGE_MEGAPIXELS per page. Image sizes are
read from the file header with Pillow; nothing is decoded, so an oversized "decompression bomb"
never gets expanded in memory. All of it runs in a worker thread, off the event loop.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from pathlib import Path

from ..errors import PlatformError

log = logging.getLogger(__name__)

# No real document needs more; a file claiming more is refused rather than counted for minutes.
MAX_COUNTED_PAGES = 10_000

_UNKNOWN = PlatformError(
    422,
    "page_count_unknown",
    "The number of pages in this document could not be read, so it cannot be processed. "
    "If it is password-protected, remove the password and try again.",
)


async def inspect_document(
    path: Path | str, detected_format: str, *, max_pages: int, max_megapixels: float
) -> int:
    """Pages this file will cost, after checking the page and image-size limits."""
    pages = await count_pages(path, detected_format)
    if pages > max_pages:
        raise PlatformError(
            422,
            "too_many_pages",
            f"This document has {pages} pages; the limit is {max_pages} pages per document. "
            "Split it into smaller documents and try again.",
            details={"limit": max_pages, "pages": pages},
        )
    if detected_format != "pdf":
        largest = await asyncio.to_thread(_largest_image, Path(path))
        if largest > max_megapixels * 1_000_000:
            size = "far too large" if largest >= _BOMB else f"too large ({largest / 1_000_000:.0f} million pixels)"
            raise PlatformError(
                422,
                "image_too_large",
                f"This image is {size}; the limit is {max_megapixels:g} million pixels. "
                "Scan it at a lower resolution and try again.",
                details={
                    "limit_megapixels": max_megapixels,
                    "megapixels": None if largest >= _BOMB else round(largest / 1_000_000, 1),
                },
            )
    return pages


_BOMB = 10**12  # "larger than Pillow will even describe" (a decompression bomb)

_UNREADABLE_IMAGE = PlatformError(
    422,
    "file_damaged",
    "The document could not be opened: the image size could not be read. The file may be damaged.",
)


def _largest_image(path: Path) -> int:
    """Width x height of the largest frame, from the headers only (no pixel data is decoded)."""
    from PIL import Image  # imported here: only uploads need it

    try:
        with Image.open(path) as image:
            largest = 0
            for frame in range(min(getattr(image, "n_frames", 1), MAX_COUNTED_PAGES)):
                image.seek(frame)
                width, height = image.size
                largest = max(largest, width * height)
            return largest
    except Image.DecompressionBombError:
        return _BOMB  # Pillow itself refuses it: far above any limit
    except Exception:
        raise _UNREADABLE_IMAGE from None


async def count_pages(path: Path | str, detected_format: str) -> int:
    """Pages this file will cost. Raises ``page_count_unknown`` (422) if that cannot be determined."""
    try:
        count = await asyncio.to_thread(_count, Path(path), detected_format)
    except PlatformError:
        raise
    except Exception as exc:  # any parser failure means "unknown", never "1"
        log.info("page count failed", extra={"format": detected_format, "error": type(exc).__name__})
        raise _UNKNOWN from None
    if not 1 <= count <= MAX_COUNTED_PAGES:
        raise _UNKNOWN
    return count


def _count(path: Path, fmt: str) -> int:
    if fmt == "pdf":
        return _pdf_pages(path)
    if fmt == "tiff":
        return _tiff_frames(path)
    return 1  # PNG, JPEG, BMP, WebP: one page each


def _pdf_pages(path: Path) -> int:
    from pypdf import PdfReader  # imported here: only uploads need it

    reader = PdfReader(path, strict=False)
    if reader.is_encrypted:
        # Many "protected" PDFs open with an empty password; anything else cannot be counted.
        if not reader.decrypt(""):
            raise _UNKNOWN
    return len(reader.pages)


def _tiff_frames(path: Path) -> int:
    """Count the image file directories (one per frame) by following the IFD chain."""
    with path.open("rb") as handle:
        header = handle.read(8)
        order = {b"II": "<", b"MM": ">"}.get(header[:2])
        if order is None or len(header) < 8 or struct.unpack(order + "H", header[2:4])[0] != 42:
            raise _UNKNOWN  # not classic TIFF (BigTIFF is not counted)
        size = path.stat().st_size
        offset = struct.unpack(order + "I", header[4:8])[0]
        seen: set[int] = set()
        while offset:
            if offset in seen or offset + 2 > size or len(seen) >= MAX_COUNTED_PAGES:
                raise _UNKNOWN  # a loop or a pointer outside the file
            seen.add(offset)
            handle.seek(offset)
            (entries,) = struct.unpack(order + "H", handle.read(2))
            handle.seek(offset + 2 + entries * 12)
            raw = handle.read(4)
            if len(raw) < 4:
                raise _UNKNOWN
            (offset,) = struct.unpack(order + "I", raw)
        return len(seen)
