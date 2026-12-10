"""How many pages a document will cost, counted by the server before anything reaches the OCR service.

The browser never says how many pages a file has. The rules follow the OCR service's contract
(``ocr-service-main/docs/CONTRACT.md``): a PDF costs its page count, a TIFF one page per frame,
every other image one page. If the count cannot be read reliably (an encrypted or broken PDF, a
looping TIFF) the upload is refused with ``page_count_unknown`` instead of being guessed as one page.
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
