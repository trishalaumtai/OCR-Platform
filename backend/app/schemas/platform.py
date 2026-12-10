"""The platform's own API shapes, returned to the browser.

The OCR result itself is passed through unchanged (``result``). Around it we add
an envelope that says where the result came from, so the UI can never mistake a
simulated result for a real recognition of the uploaded document.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from .ocr_service import Engine, Mode, OcrResult

OcrSourceMode = Literal["mock", "live"]

# Which results view the review page opens on.
ResultView = Literal["document", "text", "tables"]
# Export formats, planned for Week 2. The first one listed for a goal is its default.
ExportFormat = Literal["docx", "txt", "xlsx", "csv", "md", "json"]


class ExtractionGoal(str, Enum):
    """What the client wants from the document, in their terms. The platform maps it to OCR settings."""

    editable_copy = "editable_copy"
    text_only = "text_only"
    tables = "tables"
    accessible = "accessible"


class MockScenario(str, Enum):
    """Which predefined fixture mock mode returns. Development only; ignored in live mode."""

    standard = "standard"
    multi_page = "multi_page"
    table = "table"
    formula = "formula"
    pictures = "pictures"
    quality_warnings = "quality_warnings"
    empty = "empty"
    failure = "failure"
    long_document = "long_document"


class ServiceOptions(BaseModel):
    """The options actually forwarded to the OCR service.

    ``mode`` and ``engine`` are ``None`` unless an expert overrode them. ``None`` means
    "not sent": the OCR service then uses its own configured defaults, which are tuned
    by whoever operates the service against their measurements.
    """

    mode: Mode | None = None
    engine: Engine | None = None
    describe_pictures: bool
    include_crops: bool


class ExpertOverrides(BaseModel):
    """Optional low-level options. Only accepted when EXPERT_MODE=true on the backend."""

    mode: Mode | None = None
    engine: Engine | None = None
    describe_pictures: bool | None = None
    include_crops: bool | None = None

    def is_empty(self) -> bool:
        return all(value is None for value in self.model_dump().values())


class UploadedFileInfo(BaseModel):
    filename: str
    content_type: str | None
    size_bytes: int
    detected_format: str


# Where a document is in its processing lifecycle. Today every successful request finishes
# synchronously ("completed"). "queued"/"running" are reserved for the future async-job flow
# (see ProcessingJobResponse); failures are reported as errors, never as a status.
ProcessingStatus = Literal["queued", "running", "completed"]


class ProcessDocumentResponse(BaseModel):
    """Body of ``POST /api/ocr/process`` (HTTP 200). Identical shape in mock and live mode."""

    # Always "completed" here. Lets the frontend tell a finished result from a future job handle.
    status: Literal["completed"] = "completed"
    # The platform job id: reopen it later (GET /api/ocr/jobs/{job_id}), or delete it.
    job_id: str
    source: OcrSourceMode
    simulated: bool
    notice: str | None = None
    mock_scenario: MockScenario | None = None
    goal: ExtractionGoal
    options: ServiceOptions
    expert_overrides_used: bool = False
    uploaded_file: UploadedFileInfo
    result: OcrResult
    # The user's saved corrections ("page:element" -> text), so a reopened result keeps them.
    corrections: dict[str, str] = Field(default_factory=dict)
    # When the job, its result and the stored file are deleted automatically (UTC, ISO 8601).
    expires_at: str | None = None


class StoredDocument(BaseModel):
    """One entry of ``GET /api/ocr/jobs`` ("My documents"): no result, just what to list."""

    job_id: str
    filename: str
    detected_format: str
    size_bytes: int
    goal: ExtractionGoal
    status: Literal["processing", "done", "failed"]
    simulated: bool
    created_at: str
    expires_at: str


class CorrectionsRequest(BaseModel):
    """Body of ``PUT /api/ocr/jobs/{job_id}/corrections``: the full set, replacing the old one."""

    corrections: dict[str, str] = Field(default_factory=dict, max_length=10_000)


class ProcessingJobResponse(BaseModel):
    """HTTP 202 body of ``POST /api/ocr/process`` and ``GET /api/ocr/jobs/{job_id}`` while a long
    document is still being processed in the background (the OCR service queues PDFs over
    OCR_SYNC_MAX_PAGES=10 pages; mock mode does the same for the ``long_document`` scenario).

    The frontend polls ``poll_url`` until it answers 200 with a ``ProcessDocumentResponse``, or an error.
    """

    status: Literal["queued", "running"]
    job_id: str
    source: OcrSourceMode
    simulated: bool
    poll_url: str


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    environment: str
    ocr_mode: OcrSourceMode
    live_service_configured: bool
    live_service_auth_configured: bool
    # Live mode only: what the OCR service's own /health says ("not_checked" in mock mode).
    ocr_service: Literal["not_checked", "ready", "degraded", "unreachable"] = "not_checked"


class GoalInfo(BaseModel):
    id: ExtractionGoal
    label: str
    description: str
    result_view: ResultView
    export_formats: list[ExportFormat]
    # The picture options this goal sends, so Advanced settings can show "Goal default (on/off)".
    describe_pictures: bool
    include_crops: bool


class MockScenarioInfo(BaseModel):
    id: MockScenario
    label: str
    description: str


class OcrCapabilities(BaseModel):
    """Body of ``GET /api/ocr/options``: what the upload form may offer."""

    ocr_mode: OcrSourceMode
    supported_extensions: list[str]
    max_upload_mb: int
    goals: list[GoalInfo]
    default_goal: ExtractionGoal
    # Expert options are listed only when enabled (EXPERT_MODE, default: development only); otherwise empty.
    expert_mode: bool
    modes: list[Mode]
    engines: list[Engine]
    # Listed only in mock mode with APP_ENV=development.
    mock_scenarios: list[MockScenarioInfo]
    # How long the backend waits for the OCR service (OCR_REQUEST_TIMEOUT). The frontend waits a
    # little longer, so the backend's clear 504 message arrives before the browser gives up.
    processing_timeout_seconds: float
    # RETENTION_HOURS: stored documents are deleted this long after upload (shown in the privacy notice).
    retention_hours: int
