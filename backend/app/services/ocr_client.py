"""The OCR integration layer: one interface, implemented by ``LiveOcrClient``.

Route handlers never talk to an OCR client directly: uploads are queued, and the dispatcher
(``services/dispatcher.py``) calls ``document_processing.run_job``, which uses an ``OcrClient``.
The client makes HTTP calls to OCR_SERVICE_URL. There is no stand-in client and no
fallback: a failing or unconfigured OCR service surfaces as an error, never as a
fake-but-plausible result. (The tests run the same client against a fake service in
``tests/fakes/``.)

Asynchronous jobs
-----------------
The OCR service answers long documents (PDFs over OCR_SYNC_MAX_PAGES=10 pages) with
``202 {job_id, status: "queued"}`` and expects ``GET /ocr/jobs/{job_id}`` polling. So ``process``
returns either a finished ``OcrRun`` or an ``OcrJob`` handle, and ``get_job`` reports on a handle:

    dispatcher -> document_processing.run_job     -> client.process -> result | service job
    route -> document_processing.get_job_status   -> client.get_job -> 200 result | 202 still running
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..config import Settings
from ..schemas.ocr_service import JobStatusValue, OcrResult
from ..schemas.platform import ServiceOptions
from .file_service import ValidatedDocument


@dataclass(frozen=True)
class OcrRun:
    """A finished synchronous OCR run: the service's result."""

    result: OcrResult


@dataclass(frozen=True)
class OcrJob:
    """An asynchronous OCR job as the platform sees it.

    ``status`` uses the service's values (queued, running, done, error). ``result`` is set only
    when ``done``; ``error`` only when ``error``.
    """

    job_id: str
    status: JobStatusValue
    result: OcrResult | None = None
    error: str | None = None


class OcrClient(Protocol):
    async def process(self, document: ValidatedDocument, options: ServiceOptions) -> OcrRun | OcrJob:
        """Run OCR on one document: a finished result, or a job handle for a long document."""
        ...

    async def get_job(self, job_id: str) -> OcrJob:
        """Current state of a job returned by ``process``. Raises PlatformError 404 if unknown."""
        ...

    async def fetch_media(self, job_id: str, filename: str) -> bytes:
        """A picture crop (PNG) from a result's ``image_url``. Raises PlatformError 404 if missing."""
        ...


def build_ocr_client(settings: Settings) -> OcrClient:
    from .live_ocr import LiveOcrClient

    return LiveOcrClient(settings)
