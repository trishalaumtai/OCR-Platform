"""Picture crops ("media") for the review page and exports.

The OCR service saves each picture it finds as ``/media/{job_id}/picture_N.png`` and serves it only
with its API key, so the browser cannot fetch it. The platform proxies it:

    browser -> GET /api/ocr/media/{job_id}/{filename} -> (live)  GET {OCR_SERVICE_URL}/media/... with the key
                                                      -> (mock)  a generated placeholder image

Only results this platform returned to the same session can be read (the stored job's
``result_job_id``, checked in routes/ocr.py), and only
``picture_N.png`` names are accepted, so the proxy cannot be used to reach anything else on the service.
"""

from __future__ import annotations

import re
import struct
import zlib
from functools import lru_cache

JOB_ID_PATTERN = r"^[A-Za-z0-9_-]{1,100}$"
FILENAME_PATTERN = r"^picture_\d{1,4}\.png$"
MAX_MEDIA_BYTES = 20 * 1024 * 1024

_IMAGE_URL = re.compile(r"^/media/([A-Za-z0-9_-]{1,100})/(picture_\d{1,4}\.png)$")


def parse_image_url(image_url: str | None) -> tuple[str, str] | None:
    """``/media/{job_id}/{filename}`` from an OCR result, split into its parts (or None)."""
    match = _IMAGE_URL.match(image_url or "")
    return (match.group(1), match.group(2)) if match else None


@lru_cache(maxsize=1)
def placeholder_png(width: int = 480, height: int = 320) -> bytes:
    """A soft violet image with diagonal stripes: clearly a stand-in, never mistaken for a real crop."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter: none
        for x in range(width):
            stripe = ((x + y) // 18) % 2 == 0
            rows += bytes((237, 233, 254) if stripe else (221, 214, 254))  # violet-100 / violet-200
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )
