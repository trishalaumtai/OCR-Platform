"""What the export routes and the ZIP worker share around the exporters (``services/exports``).

The exporters are pure and synchronous: given a stored job, its original upload and the picture
crops that could be fetched, they write one file. This module gathers those inputs (asynchronously:
crops come from the OCR service), and provides the safe names and headers for what is sent back.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote

from ..schemas.platform import ExportAvailability
from ..storage.documents import DocumentStore
from ..storage.files import FileStore
from . import exports
from .media import parse_image_url
from .ocr_client import OcrClient
from .picture_copies import picture

log = logging.getLogger(__name__)

CROP_FETCHES_AT_ONCE = 4


def original_path(job: dict, files: FileStore) -> Path | None:
    """The job's stored upload, if it is still on disk."""
    stored_as = (job.get("file") or {}).get("stored_as")
    return files.path_of(stored_as) if stored_as else None


def export_availability(job: dict, files: FileStore) -> list[ExportAvailability]:
    """Every export format, in ``exports.FORMATS`` order, and whether this finished job has it."""
    reasons = exports.availability(job, original_available=original_path(job, files) is not None)
    return [
        ExportAvailability(format=fmt, available=reasons.get(fmt) is None, reason=reasons.get(fmt))
        for fmt in exports.FORMATS
    ]


async def prefetch_crops(client: OcrClient, job: dict, fmt: str, store: DocumentStore) -> dict[str, bytes]:
    """The picture crops this format uses: the platform's copies, else from the OCR service. Missing
    or unreachable crops are left out (the exporter does without them); only this job's own crops
    are asked for."""
    wanted = [url for url in exports.needed_crops(job, fmt) if _own_crop(job, url)]
    if not wanted:
        return {}
    gate = asyncio.Semaphore(CROP_FETCHES_AT_ONCE)
    crops: dict[str, bytes] = {}

    async def fetch(url: str) -> None:
        service_job, filename = parse_image_url(url)  # type: ignore[misc]  (checked by _own_crop)
        async with gate:
            try:
                crops[url] = await picture(client, store, job["id"], service_job, filename)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 (a missing crop never stops an export)
                log.info("crop unavailable for export", extra={"job_id": job.get("id"), "error": type(error).__name__})

    await asyncio.gather(*(fetch(url) for url in dict.fromkeys(wanted)))
    return crops


def _own_crop(job: dict, url: str) -> bool:
    parsed = parse_image_url(url)
    return parsed is not None and parsed[0] == job.get("result_job_id")


def content_disposition(filename: str) -> str:
    """``attachment`` with an ASCII fallback name and the exact UTF-8 name (RFC 5987/6266)."""
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r'[^A-Za-z0-9._ ()-]', "_", ascii_name).strip() or "export"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


def download_headers(filename: str) -> dict[str, str]:
    return {
        "Content-Disposition": content_disposition(filename),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }


# ── names inside a ZIP ─────────────────────────────────────────────────────────

_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
_WINDOWS_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.IGNORECASE)
MAX_NAME_CHARS = 100


def safe_name(name: str | None, *, fallback: str = "document") -> str:
    """One path component that is safe on every system: no separators, no ``..``, no control or
    reserved characters, not a reserved Windows device name, not empty, at most 100 characters."""
    text = unicodedata.normalize("NFC", name or "")
    text = _UNSAFE.sub("_", text)
    text = text.replace("..", "_")
    text = re.sub(r"\s+", " ", text).strip(" .")
    if _WINDOWS_RESERVED.match(text):
        text = f"_{text}"
    text = text[:MAX_NAME_CHARS].rstrip(" .")
    return text or fallback


def document_stem(job: dict) -> str:
    """The base name for a document's entries: its uploaded file name without the extension."""
    name = (job.get("file") or {}).get("name") or ""
    stem = name.rsplit(".", 1)[0] if "." in name.strip(".") else name
    return safe_name(stem)


class UniqueNames:
    """Hands out names that were not used before (compared case-insensitively, as Windows does):
    ``name``, then ``name (2)``, ``name (3)``..."""

    def __init__(self) -> None:
        self._used: set[str] = set()

    def take(self, name: str, suffix: str = "") -> str:
        candidate, n = name, 1
        while f"{candidate}{suffix}".lower() in self._used:
            n += 1
            candidate = f"{name} ({n})"
        self._used.add(f"{candidate}{suffix}".lower())
        return candidate
