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
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..config import Settings
from ..schemas.ocr_service import OcrResult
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


def build_ocr_client(settings: Settings) -> OcrClient:
    # Imported here so each implementation module stays independent of the other.
    if settings.ocr_mock_mode:
        from .mock_ocr import MockOcrClient

        return MockOcrClient(settings)
    from .live_ocr import LiveOcrClient

    return LiveOcrClient(settings)
