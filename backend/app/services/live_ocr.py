"""Live OCR client: forwards a document to the existing OCR service over HTTP.

Status (Day 3): implemented and unit-tested against a fake transport, but never
run against the real service. It is only constructed when OCR_MOCK_MODE=false,
so mock mode can never reach OCR_SERVICE_URL.

Implemented:
- POST {OCR_SERVICE_URL}/ocr with the multipart field ``document`` and the options
  as query parameters (describe_pictures, include_crops, async=false, and mode/engine
  only when an expert set them, so the service otherwise uses its own defaults),
  exactly as ocr-service-main/app/main.py expects.
- ``Authorization: Bearer <OCR_SERVICE_API_KEY>`` when a key is configured.
- Timeout (OCR_REQUEST_TIMEOUT) and connection errors mapped to clear platform errors.
- Validation of the response against the OcrResult contract.

Not yet implemented (later milestones):
- Async jobs: the service answers 202 + job handle for PDFs over OCR_SYNC_MAX_PAGES (10)
  pages. We report that clearly instead of polling ``/ocr/jobs/{job_id}``.
- Proxying picture crops from ``/media/{job_id}/{filename}``, batch, ``/v1/models``.
"""

from __future__ import annotations

import logging

import httpx
from pydantic import ValidationError

from ..config import Settings
from ..errors import PlatformError
from ..schemas.ocr_service import JobAccepted, OcrResult
from ..schemas.platform import MockScenario, ServiceOptions
from .file_service import ValidatedDocument
from .ocr_client import OcrRun

log = logging.getLogger(__name__)


class LiveOcrClient:
    source = "live"

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        # ``transport`` lets tests substitute a fake server; production uses the real network.
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        key = self._settings.ocr_service_api_key.get_secret_value().strip()
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def process(
        self,
        document: ValidatedDocument,
        options: ServiceOptions,
        mock_scenario: MockScenario | None = None,  # ignored: live mode never serves fixtures
    ) -> OcrRun:
        if not self._settings.live_service_configured:
            raise PlatformError(
                503,
                "live_service_not_configured",
                "Live OCR mode is enabled but OCR_SERVICE_URL is not set. "
                "Set OCR_SERVICE_URL in backend/.env or switch back to OCR_MOCK_MODE=true.",
            )

        params = {
            "describe_pictures": str(options.describe_pictures).lower(),
            "include_crops": str(options.include_crops).lower(),
            "async": "false",
        }
        # Not sending mode/engine lets the service apply its own configured defaults.
        if options.mode is not None:
            params["mode"] = options.mode.value
        if options.engine is not None:
            params["engine"] = options.engine.value
        # The canonical type of the detected content, not whatever the browser claimed.
        files = {"document": (document.filename, document.data, document.media_type)}

        try:
            async with httpx.AsyncClient(
                base_url=self._settings.ocr_service_url,
                timeout=self._settings.ocr_request_timeout,
                transport=self._transport,
            ) as client:
                response = await client.post("/ocr", params=params, files=files, headers=self._headers())
        except httpx.TimeoutException:
            raise PlatformError(
                504, "ocr_service_timeout", f"The OCR service did not answer within {self._settings.ocr_request_timeout:g} seconds."
            )
        except httpx.RequestError as exc:
            log.warning("OCR service unreachable", extra={"error": type(exc).__name__})
            raise PlatformError(503, "ocr_service_unreachable", "Could not connect to the OCR service.")

        outcome = self._interpret(response)
        if isinstance(outcome, JobAccepted):
            # Future: return an OcrJob here (see ocr_client.AsyncOcrClient) instead of failing.
            raise PlatformError(
                501,
                "async_job_not_supported",
                f"The OCR service queued this document as a background job ({outcome.job_id}), "
                "which the platform cannot follow yet. Documents over 10 pages are processed this way; "
                "please try a shorter document for now.",
            )
        return OcrRun(result=outcome, source="live", simulated=False)

    @staticmethod
    def _detail(response: httpx.Response) -> str:
        """The service's FastAPI error body is {"detail": "..."}; fall back to raw text."""
        try:
            detail = response.json().get("detail")
            if isinstance(detail, str):
                return detail
        except (ValueError, AttributeError):
            pass
        return response.text[:300] or response.reason_phrase

    def _interpret(self, response: httpx.Response) -> OcrResult | JobAccepted:
        """A finished result (200), a queued job handle (202), or a PlatformError for anything else."""
        status = response.status_code
        if status == 200:
            try:
                return OcrResult.model_validate(response.json())
            except (ValueError, ValidationError):
                raise PlatformError(
                    502, "invalid_ocr_response", "The OCR service returned a response that does not match its contract."
                )
        if status == 202:
            try:
                return JobAccepted.model_validate(response.json())
            except (ValueError, ValidationError):
                raise PlatformError(
                    502, "invalid_ocr_response", "The OCR service queued the document but returned an unreadable job handle."
                )
        detail = self._detail(response)
        if status in (401, 403):
            # A credentials problem on our side, not the user's: report it as a gateway error.
            raise PlatformError(502, "ocr_service_auth_failed", "The OCR service rejected the platform's credentials.")
        if status == 413:
            raise PlatformError(413, "file_too_large", f"The OCR service rejected the file as too large: {detail}")
        if status == 422:
            raise PlatformError(422, "ocr_service_rejected_document", f"The OCR service could not accept the document: {detail}")
        if status == 504:
            raise PlatformError(504, "ocr_service_timeout", f"The OCR service timed out: {detail}")
        raise PlatformError(502, "ocr_service_failed", f"The OCR service failed (HTTP {status}): {detail}")
