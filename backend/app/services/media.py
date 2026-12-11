"""Picture crops ("media") for the review page and exports.

The OCR service saves each picture it finds as ``/media/{job_id}/picture_N.png`` and serves it only
with its API key, so the browser cannot fetch it. The platform proxies it:

    browser -> GET /api/ocr/media/{job_id}/{filename} -> GET {OCR_SERVICE_URL}/media/... with the key

Only results this platform returned to the same session can be read (the stored job's
``result_job_id``, checked in routes/ocr.py), and only
``picture_N.png`` names are accepted, so the proxy cannot be used to reach anything else on the service.
"""

from __future__ import annotations

import re

JOB_ID_PATTERN = r"^[A-Za-z0-9_-]{1,100}$"
FILENAME_PATTERN = r"^picture_\d{1,4}\.png$"
MAX_MEDIA_BYTES = 20 * 1024 * 1024

_IMAGE_URL = re.compile(r"^/media/([A-Za-z0-9_-]{1,100})/(picture_\d{1,4}\.png)$")


def parse_image_url(image_url: str | None) -> tuple[str, str] | None:
    """``/media/{job_id}/{filename}`` from an OCR result, split into its parts (or None)."""
    match = _IMAGE_URL.match(image_url or "")
    return (match.group(1), match.group(2)) if match else None
