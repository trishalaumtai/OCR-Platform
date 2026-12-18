"""The platform's own API shapes, returned to the browser.

The OCR result itself is passed through unchanged (``result``). Around it we add
an envelope with the platform job, the goal, the options used and the uploaded file.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from .ocr_service import Engine, Mode, OcrResult

# Which results view the review page opens on.
ResultView = Literal["document", "text", "tables", "fields"]
# Export formats, all generated on the server (services/exports/). The first one listed for a goal
# is the one it recommends; users may pick any available format.
ExportFormat = Literal["docx", "pdf", "xlsx", "txt", "md", "csv", "json", "html", "tex", "images"]
# Background ZIP exports offer the same formats.
BatchExportFormat = ExportFormat


class ExtractionGoal(str, Enum):
    """What the client wants from the document, in their terms. The platform maps it to OCR settings.
    Listed in the order the upload page shows them. Ids are never renamed: stored jobs keep theirs."""

    editable_copy = "editable_copy"
    text_only = "text_only"
    searchable_pdf = "searchable_pdf"
    tables = "tables"
    key_information = "key_information"  # fields found by services/fields/rules.py
    accessible = "accessible"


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


class ExportAvailability(BaseModel):
    format: ExportFormat
    available: bool
    # Why not, when unavailable: no_tables, no_text, no_positions, original_missing, unsupported_source
    # (a download of one table can also give table_not_found; a ZIP of images, no_images).
    reason: str | None = None


# ── key information (services/fields; Priority 1 contract §1) ─────────────────

# Document categories of the "Extract key information" goal (services/fields/catalogue.py).
FieldCategory = Literal[
    "general", "invoice", "receipt", "purchase_order", "financial", "application_form", "government_form", "custom",
]
FieldSource = Literal["document", "ai", "ai_inferred", "user"]
# Custom field names: at most 20, each 1-60 characters once trimmed (checked by clean_custom_fields).
CustomFieldName = Annotated[str, StringConstraints(max_length=200)]


class FieldValue(BaseModel):
    """One value of a field: text as written in the document (or by the user), where it was found."""

    value: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    # ISO date, plain decimal amount, cleaned reference... or null when not certain (e.g. 03/04/2024).
    normalized: Annotated[str, StringConstraints(max_length=500)] | None = None
    page: int | None = Field(default=None, ge=0, le=100_000)  # 0-based
    element: int | None = Field(default=None, ge=0, le=100_000)  # 0-based index on that page
    evidence: Annotated[str, StringConstraints(max_length=300)] | None = None
    source: FieldSource


class CorrectedFieldValue(FieldValue):
    """A value the user saved (typed, or an AI suggestion they accepted)."""

    model_config = ConfigDict(extra="forbid")
    source: Literal["user", "ai", "ai_inferred"]


class ReviewedField(BaseModel):
    key: str
    label: str
    kind: str
    multiple: bool
    status: Literal["found", "missing"]
    values: list[FieldValue]
    corrected: bool = False
    original_values: list[FieldValue] = Field(default_factory=list)  # what the rules found


class LineItemRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Annotated[str, StringConstraints(max_length=500)] | None = None
    quantity: Annotated[str, StringConstraints(max_length=500)] | None = None
    unit_price: Annotated[str, StringConstraints(max_length=500)] | None = None
    amount: Annotated[str, StringConstraints(max_length=500)] | None = None
    page: int | None = Field(default=None, ge=0, le=100_000)  # 0-based
    table: int | None = Field(default=None, ge=1, le=100_000)  # 1-based, numbered like the exports


class ReviewedLineItems(BaseModel):
    columns: list[str]
    rows: list[LineItemRow]
    source: str = "document"
    corrected: bool = False


class FormField(BaseModel):
    """A labelled line ("Label: value") or a two-cell table row of a form (read-only: users fix it
    by correcting the OCR text and extracting again). Priority 2 contract §B1."""

    id: str  # "f1", "f2"... in reading order
    label: str = Field(max_length=120)
    value: str = Field(max_length=500)
    page: int = Field(ge=0)  # 0-based
    element: int = Field(ge=0)  # 0-based index on that page
    evidence: str = Field(default="", max_length=300)


class ReviewedCheckbox(BaseModel):
    """A checkbox the OCR wrote as a glyph (☐ ☒ [x] ...), with the user's tick applied. Boxes the OCR
    could not read (e.g. returned as a picture) are missing, so the list can be incomplete."""

    id: str  # "c1", "c2"... in reading order
    label: str = Field(max_length=200)
    group: str | None = Field(default=None, max_length=120)  # e.g. "Gender" (from "Gender:")
    checked: bool  # reviewed: the user's correction when there is one
    page: int = Field(ge=0)  # 0-based
    element: int = Field(ge=0)
    evidence: str = Field(default="", max_length=300)
    corrected: bool = False
    original_checked: bool  # as read from the text


class ReviewedFields(BaseModel):
    """The document's key information with the user's corrections applied (fields.reviewed_fields)."""

    category: FieldCategory
    custom_fields: list[str] = Field(default_factory=list)
    extracted_at: str
    method: str = "rules"
    items: list[ReviewedField]
    line_items: ReviewedLineItems | None = None
    # Priority 2: null for categories without form fields / when no checkbox was found, and for
    # key information extracted before these existed.
    form_fields: list[FormField] | None = None
    checkboxes: list[ReviewedCheckbox] | None = None


class FieldExtractRequest(BaseModel):
    """Body of ``POST /api/ocr/jobs/{job_id}/fields/extract``."""

    model_config = ConfigDict(extra="forbid")
    category: FieldCategory = "general"
    custom_fields: list[CustomFieldName] = Field(default_factory=list, max_length=20)


class FieldCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # [] = the user says the field is not in the document.
    values: list[CorrectedFieldValue] = Field(max_length=50)


class LineItemsCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[LineItemRow] = Field(max_length=500)


class CheckboxCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checked: StrictBool


# ``"checkboxes": {"c1": {"checked": true}, ...}``: the user's ticks, per checkbox id.
CheckboxCorrections = dict[Annotated[str, StringConstraints(max_length=20)], CheckboxCorrection]


class FieldCorrectionsRequest(BaseModel):
    """Body of ``PUT /api/ocr/jobs/{job_id}/fields/corrections``: the whole map, replacing the old one.
    Keys are field keys of the job's key information, plus ``line_items`` for the line-item rows and
    ``checkboxes`` for the ticks (``{"c1": {"checked": true}}``)."""

    model_config = ConfigDict(extra="forbid")
    corrections: dict[
        Annotated[str, StringConstraints(max_length=40)],
        FieldCorrection | LineItemsCorrection | Annotated[CheckboxCorrections, Field(max_length=300)],
    ] = Field(default_factory=dict, max_length=200)


class ProcessDocumentResponse(BaseModel):
    """Body of ``GET /api/ocr/jobs/{job_id}`` (HTTP 200) for a finished document."""

    # Always "completed" here. Lets the frontend tell a finished result from a future job handle.
    status: Literal["completed"] = "completed"
    # The platform job id: reopen it later (GET /api/ocr/jobs/{job_id}), or delete it.
    job_id: str
    goal: ExtractionGoal
    options: ServiceOptions
    expert_overrides_used: bool = False
    uploaded_file: UploadedFileInfo
    result: OcrResult
    # The user's saved corrections ("page:element" -> text), so a reopened result keeps them.
    corrections: dict[str, str] = Field(default_factory=dict)
    # When the job, its result and the stored file are deleted automatically (UTC, ISO 8601).
    expires_at: str | None = None
    # Every export format (in services/exports FORMATS order) and whether this document can be
    # downloaded in it (GET /api/ocr/jobs/{job_id}/export?format=...).
    exports: list[ExportAvailability] = Field(default_factory=list)
    # Key information (any goal, once extracted), with the user's field corrections applied.
    fields: ReviewedFields | None = None


class StoredDocument(BaseModel):
    """One entry of ``GET /api/ocr/jobs`` ("My documents"): no result, just what to list."""

    job_id: str
    filename: str
    detected_format: str
    size_bytes: int
    goal: ExtractionGoal
    status: Literal["queued", "processing", "done", "failed"]
    created_at: str
    expires_at: str
    pages: int | None = None
    batch_id: str | None = None
    # When it started being processed and when it finished (UTC, ISO 8601), if it has.
    started_at: str | None = None
    completed_at: str | None = None
    attempts: int = 0
    # For a failed document: a stable code (e.g. ocr_service_timeout) and whether "Try again" works.
    error_code: str | None = None
    retryable: bool = False


class CorrectionsRequest(BaseModel):
    """Body of ``PUT /api/ocr/jobs/{job_id}/corrections``: the full set, replacing the old one."""

    corrections: dict[str, str] = Field(default_factory=dict, max_length=10_000)


class ProcessingJobResponse(BaseModel):
    """HTTP 202 body of ``POST /api/ocr/process`` and ``GET /api/ocr/jobs/{job_id}`` while a long
    document is still being processed in the background (the OCR service queues PDFs over
    OCR_SYNC_MAX_PAGES=10 pages).

    The frontend polls ``poll_url`` until it answers 200 with a ``ProcessDocumentResponse``, or an error.
    """

    status: Literal["queued", "running"]
    job_id: str
    poll_url: str
    batch_id: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    environment: str
    live_service_configured: bool
    live_service_auth_configured: bool
    # What the OCR service's own /health says ("not_configured" when OCR_SERVICE_URL is empty).
    ocr_service: Literal["ready", "degraded", "unreachable", "not_configured"] = "not_configured"


class GoalInfo(BaseModel):
    id: ExtractionGoal
    label: str
    description: str
    result_view: ResultView
    export_formats: list[ExportFormat]
    # The picture options this goal sends, so Advanced settings can show "Goal default (on/off)".
    describe_pictures: bool
    include_crops: bool
    # Whether the upload form offers "Extract pictures and figures" / "Describe pictures in words"
    # (the ``extract_pictures`` / ``describe_pictures`` upload and batch fields) for this goal.
    picture_options: bool = True
    # False for a goal that is listed but cannot be chosen yet (uploads with it answer 422
    # goal_unavailable); ``unavailable_reason`` then says why (e.g. "planned").
    available: bool = True
    unavailable_reason: str | None = None


class OcrCapabilities(BaseModel):
    """Body of ``GET /api/ocr/options``: what the upload form may offer."""

    supported_extensions: list[str]
    max_upload_mb: int
    goals: list[GoalInfo]
    default_goal: ExtractionGoal
    # Expert options are listed only when enabled (EXPERT_MODE, default: development only); otherwise empty.
    expert_mode: bool
    modes: list[Mode]
    engines: list[Engine]
    # How long the backend waits for the OCR service (OCR_REQUEST_TIMEOUT). The frontend waits a
    # little longer, so the backend's clear 504 message arrives before the browser gives up.
    processing_timeout_seconds: float
    # RETENTION_HOURS: stored documents are deleted this long after upload (shown in the privacy notice).
    retention_hours: int
    # Upload and batch limits (all configurable on the server; docs/ARCHITECTURE.md §5.13).
    max_pages_per_document: int = 50
    max_image_megapixels: float = 90
    max_files_per_batch: int = 10
    max_batch_size_mb: int = 500
    max_batch_pages: int = 500
    max_concurrent_uploads: int = 2
    max_job_attempts: int = 3


class BatchCreateRequest(BaseModel):
    """Body of ``POST /api/ocr/batches``: one goal for every document of the batch."""

    goal: ExtractionGoal
    # How many files the browser is about to upload (shown as "3 of 10 uploaded" after a refresh).
    planned_documents: int = Field(ge=1, le=1000)
    # key_information batches only (ignored for other goals): what every document is searched for.
    field_category: FieldCategory = "general"
    custom_fields: list[CustomFieldName] = Field(default_factory=list, max_length=20)
    # Picture options for every document of the batch (goals with ``picture_options`` only; they
    # can only turn options on): save each picture's image / describe each picture in words.
    extract_pictures: bool | None = None
    describe_pictures: bool | None = None
    # A large selection is split into several batches: this one is part ``part_number`` of
    # ``part_count`` (shown as "Batch 1 of 3"). Both or neither.
    part_number: int | None = Field(None, ge=1, le=1000)
    part_count: int | None = Field(None, ge=2, le=1000)

    @model_validator(mode="after")
    def _part_in_range(self) -> "BatchCreateRequest":
        if (self.part_number is None) != (self.part_count is None):
            raise ValueError("part_number and part_count go together")
        if self.part_number is not None and self.part_number > self.part_count:
            raise ValueError("part_number is larger than part_count")
        return self


class BatchCounts(BaseModel):
    queued: int = 0
    processing: int = 0
    done: int = 0
    failed: int = 0


class BatchSummary(BaseModel):
    """A batch and its progress, computed from its documents."""

    batch_id: str
    goal: ExtractionGoal
    planned_documents: int
    documents: int
    pages: int
    size_bytes: int
    counts: BatchCounts
    # done + failed, out of planned_documents (or documents, if more were added)
    finished: bool
    created_at: str
    expires_at: str
    # Set when the batch is one part of a split selection (see BatchCreateRequest).
    part_number: int | None = None
    part_count: int | None = None


class ClearedBatchesResponse(BaseModel):
    """``DELETE /api/ocr/batches``: how many finished batches were removed from the list."""

    cleared: int


class BatchDetail(BatchSummary):
    """``GET /api/ocr/batches/{batch_id}``: the batch and its documents (no results: open each one)."""

    items: list[StoredDocument]


# ── background ZIP exports ────────────────────────────────────────────────────

_ID = StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,100}$")


class ExportCreateRequest(BaseModel):
    """Body of ``POST /api/ocr/exports``: exactly one of ``job_ids`` and ``batch_id``.

    ``format`` is checked by the route (422 invalid_export_format): one of the export formats or
    ``images`` (the picture crops)."""

    format: str = Field(max_length=20)
    job_ids: list[Annotated[str, _ID]] | None = Field(default=None, max_length=10_000)
    batch_id: Annotated[str, _ID] | None = None
    # Language of the labels the files contain ("Page 1 of 3", "Table 1"...): the interface's.
    language: Literal["en", "ms"] = "en"
    # Presentation preset for docx, xlsx and html files (services/exports/style.py).
    style: Literal["professional", "minimal", "original"] = "professional"
    # Running headers, footers and logos repeated on later pages: written once, or kept.
    repeats: Literal["leave_out", "keep"] = "leave_out"


class ExportJob(BaseModel):
    """A background ZIP export and its progress: counts of documents handled so far."""

    export_id: str
    status: Literal["queued", "running", "done", "failed"]
    format: BatchExportFormat
    batch_id: str | None = None
    total: int
    completed: int = 0  # exported
    failed: int = 0
    skipped: int = 0  # not finished, or nothing to export in this format
    created_at: str
    # Deleted automatically then: never later than the documents it contains.
    expires_at: str
    download_url: str | None = None  # set once status is "done"
    error_code: str | None = None


class DeletedExportResponse(BaseModel):
    status: str = "deleted"
    export_id: str
