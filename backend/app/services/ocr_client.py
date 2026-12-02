"""The OCR integration layer: one interface, two implementations.

Route handlers never talk to an OCR client directly; they call
``document_processing.process_document``, which uses an ``OcrClient``.
Which client is used is decided once, at startup, from ``OCR_MOCK_MODE``:

    OCR_MOCK_MODE=true   -> MockOcrClient  (predefined fixtures, no network)
    OCR_MOCK_MODE=false  -> LiveOcrClient  (HTTP calls to OCR_SERVICE_URL)

Both return an ``OcrRun``, so the frontend cannot tell the difference except
through the explicit ``source``/``simulated`` fields. There is intentionally no
automatic fallback from live to mock: a failing live service must surface as an
error, never as a fake-but-plausible result.

Future: asynchronous jobs
-------------------------
The OCR service answers long documents (PDFs over OCR_SYNC_MAX_PAGES=10 pages) with
``202 {job_id, status: "queued"}`` and expects ``GET /ocr/jobs/{job_id}`` polling.
The platform does not do this yet (live mode reports ``async_job_not_supported``).
``OcrJob`` and ``AsyncOcrClient`` below fix the shape of that future work so it can be
added beside ``process`` without changing the route or the synchronous clients:

    route -> document_processing.submit_document -> AsyncOcrClient.submit   -> 202 ProcessingJobResponse
    route -> document_processing.get_job_status  -> AsyncOcrClient.get_job  -> 200 result / 202 still running

Nothing implements ``AsyncOcrClient`` yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..config import Settings
from ..schemas.ocr_service import JobStatusValue, OcrResult
from ..schemas.platform import MockScenario, OcrSourceMode, ServiceOptions
from .file_service import ValidatedDocument


@dataclass(frozen=True)
class OcrRun:
    """What an OCR client returns: the service's result plus where it came from."""

    result: OcrResult
    source: OcrSourceMode
    simulated: bool
    notice: str | None = None
    mock_scenario: MockScenario | None = None


class OcrClient(Protocol):
    source: OcrSourceMode

    async def process(
        self,
        document: ValidatedDocument,
        options: ServiceOptions,
        mock_scenario: MockScenario | None = None,
    ) -> OcrRun:
        """Run OCR on one document. ``mock_scenario`` is only honoured by the mock client."""
        ...


@dataclass(frozen=True)
class OcrJob:
    """FUTURE: an asynchronous OCR job as the platform sees it.

    ``status`` uses the service's values (queued, running, done, error). ``result`` is set only
    when ``done``; ``error`` only when ``error``.
    """

    job_id: str
    status: JobStatusValue
    source: OcrSourceMode
    simulated: bool
    result: OcrResult | None = None
    error: str | None = None


class AsyncOcrClient(OcrClient, Protocol):
    """FUTURE: an OCR client that can also queue long documents and report on them later.

    Planned for when the platform supports the service's async jobs. A mock implementation
    would serve a "long document" fixture through the same queued -> running -> done steps.
    """

    async def submit(self, document: ValidatedDocument, options: ServiceOptions) -> OcrJob:
        """Queue the document. Returns immediately with status ``queued``."""
        ...

    async def get_job(self, job_id: str) -> OcrJob:
        """Current state of a job previously returned by ``submit``."""
        ...


def build_ocr_client(settings: Settings) -> OcrClient:
    # Imported here so each implementation module stays independent of the other.
    if settings.ocr_mock_mode:
        from .mock_ocr import MockOcrClient

        return MockOcrClient(settings)
    from .live_ocr import LiveOcrClient

    return LiveOcrClient(settings)
