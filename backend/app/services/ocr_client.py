"""The OCR integration layer: one interface, two implementations.

Route handlers never talk to an OCR client directly: uploads are queued, and the dispatcher
(``services/dispatcher.py``) calls ``document_processing.run_job``, which uses an ``OcrClient``.
Which client is used is decided once, at startup, from ``OCR_MOCK_MODE``:

    OCR_MOCK_MODE=true   -> MockOcrClient  (predefined fixtures, no network)
    OCR_MOCK_MODE=false  -> LiveOcrClient  (HTTP calls to OCR_SERVICE_URL)

Both return an ``OcrRun``, so the frontend cannot tell the difference except
through the explicit ``source``/``simulated`` fields. There is intentionally no
automatic fallback from live to mock: a failing live service must surface as an
error, never as a fake-but-plausible result.

Asynchronous jobs
-----------------
The OCR service answers long documents (PDFs over OCR_SYNC_MAX_PAGES=10 pages) with
``202 {job_id, status: "queued"}`` and expects ``GET /ocr/jobs/{job_id}`` polling. So ``process``
returns either a finished ``OcrRun`` or an ``OcrJob`` handle, and ``get_job`` reports on a handle:

    dispatcher -> document_processing.run_job     -> client.process -> result | service job
    route -> document_processing.get_job_status   -> client.get_job -> 200 result | 202 still running

The mock client does the same for its ``long_document`` scenario, so the whole path can be used
and tested before the live service is connected.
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


@dataclass(frozen=True)
class OcrJob:
    """An asynchronous OCR job as the platform sees it.

    ``status`` uses the service's values (queued, running, done, error). ``result`` is set only
    when ``done``; ``error`` only when ``error``.
    """

    job_id: str
    status: JobStatusValue
    source: OcrSourceMode
    simulated: bool
    result: OcrResult | None = None
    error: str | None = None


class OcrClient(Protocol):
    source: OcrSourceMode

    async def process(
        self,
        document: ValidatedDocument,
        options: ServiceOptions,
        mock_scenario: MockScenario | None = None,
    ) -> OcrRun | OcrJob:
        """Run OCR on one document: a finished result, or a job handle for a long document.
        ``mock_scenario`` is only honoured by the mock client."""
        ...

    async def get_job(self, job_id: str) -> OcrJob:
        """Current state of a job returned by ``process``. Raises PlatformError 404 if unknown."""
        ...

    async def fetch_media(self, job_id: str, filename: str) -> bytes:
        """A picture crop (PNG) from a result's ``image_url``. Raises PlatformError 404 if missing."""
        ...


def build_ocr_client(settings: Settings) -> OcrClient:
    # Imported here so each implementation module stays independent of the other.
    if settings.ocr_mock_mode:
        from .mock_ocr import MockOcrClient

        return MockOcrClient(settings)
    from .live_ocr import LiveOcrClient

    return LiveOcrClient(settings)
