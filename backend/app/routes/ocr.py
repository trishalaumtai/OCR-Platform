from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path as FsPath

from fastapi import APIRouter, Depends, File, Form, Header, Path, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel

from ..config import Settings
from ..dependencies import (
    get_accounts, get_export_files, get_file_store, get_ocr_client, get_owner, get_settings, get_store, get_user,
)
from ..errors import PlatformError
from ..schemas.ocr_service import Engine, Mode
from ..schemas.platform import (
    BatchCounts,
    BatchCreateRequest,
    BatchDetail,
    BatchSummary,
    ClearedBatchesResponse,
    ExpertOverrides,
    ExtractionGoal,
    OcrCapabilities,
    CorrectionsRequest,
    ProcessDocumentResponse,
    ProcessingJobResponse,
    StoredDocument,
)
from ..services.document_processing import JOB_GONE, build_job, get_job_status, queued_response
from ..services.file_service import CANONICAL_MEDIA_TYPES, SUPPORTED_EXTENSIONS, validate_upload
from ..services.media import FILENAME_PATTERN, JOB_ID_PATTERN
from ..services.identity import owner_of
from ..services.limits import admit_ocr_submission, limits_from, refusal
from ..services.job_poller import UNCERTAIN_FAILURES
from ..services.key_information import KEY_INFORMATION_GOAL, field_request
from ..services.page_count import inspect_document
from ..services.pdf_unlock import MAX_PASSWORD_CHARS, unlock_if_needed
from ..services.ocr_client import OcrClient
from ..services.picture_copies import picture
from ..services.processing_policy import DEFAULT_GOAL, PictureOptions, goal_catalogue, require_available_goal
from ..dependencies import get_ai_tasks
from ..storage.accounts import AccountStore
from ..storage.ai_tasks import AiTaskStore
from ..storage.documents import DocumentStore
from ..storage.export_files import ExportFiles
from ..storage.files import FileStore

router = APIRouter(prefix="/ocr", tags=["ocr"])

_ERROR_RESPONSES = {
    202: {"model": ProcessingJobResponse, "description": "Accepted and queued: poll poll_url for the result"},
    401: {"description": "Not signed in (auth_required)"},
    403: {"description": "Account disabled, or a request from a page that is not allowed"},
    404: {"description": "batch_id names no batch of this user (batch_not_found)"},
    413: {"description": "File larger than MAX_FILE_SIZE_MB (file_too_large)"},
    422: {
        "description": "Unsupported, empty, mislabelled or damaged file, too_many_pages, image_too_large, "
        "batch_limit_exceeded, invalid option, or expert options while they are not available"
    },
    429: {
        "description": "too_many_uploads, ip_rate_limited, user_rate_limited, daily_page_quota_exceeded or "
        "queue_full (with Retry-After and details)"
    },
}


JOB_ID = r"^[A-Za-z0-9_-]{1,100}$"
# Correction keys are "page:element" (utils/edits.ts in the frontend); texts are capped per entry.
_CORRECTION_KEY = re.compile(r"^\d{1,5}:\d{1,5}$")
MAX_CORRECTION_CHARS = 20_000
_IDEMPOTENCY_KEY = r"^[A-Za-z0-9_-]{8,100}$"


class _SameRequest(Exception):
    """A repeated submission (same Idempotency-Key) whose job is still processing or done."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id


class DeletedJobResponse(BaseModel):
    """The job, its result and its stored file were deleted (immediately and for good)."""

    status: str = "deleted"
    job_id: str


@router.get("/options", response_model=OcrCapabilities, summary="Upload form options")
async def ocr_options(settings: Settings = Depends(get_settings)) -> OcrCapabilities:
    return OcrCapabilities(
        supported_extensions=list(SUPPORTED_EXTENSIONS),
        max_upload_mb=settings.max_upload_mb,
        goals=goal_catalogue(),
        default_goal=DEFAULT_GOAL,
        expert_mode=settings.expert_options_enabled,
        modes=list(Mode) if settings.expert_options_enabled else [],
        engines=list(Engine) if settings.expert_options_enabled else [],
        processing_timeout_seconds=settings.ocr_request_timeout,
        retention_hours=settings.retention_hours,
        max_pages_per_document=settings.max_pages_per_document,
        max_image_megapixels=settings.max_image_megapixels,
        max_files_per_batch=settings.max_files_per_batch,
        max_batch_size_mb=settings.max_batch_size_mb,
        max_batch_pages=settings.max_batch_pages,
        max_concurrent_uploads=settings.max_concurrent_uploads,
        max_job_attempts=settings.max_job_attempts,
    )


@router.post(
    "/process",
    status_code=202,
    response_model=ProcessingJobResponse | ProcessDocumentResponse,
    responses=_ERROR_RESPONSES,
    summary="Upload one document (it is queued for OCR)",
)
async def process(
    document: UploadFile = File(..., description="PDF, JPG/JPEG, PNG, BMP, TIF/TIFF or WebP"),
    goal: ExtractionGoal = Form(DEFAULT_GOAL, description="What the client wants from the document"),
    batch_id: str | None = Form(
        None, pattern=JOB_ID, description="Add the document to this batch (its goal is used, not ``goal``)"
    ),
    mode: Mode | None = Form(None, description="Expert only"),
    engine: Engine | None = Form(None, description="Expert only"),
    describe_pictures: bool | None = Form(
        None,
        description="true: describe each picture in words (any goal but searchable_pdf; not an expert option). "
        "false: expert only (turns the goal's descriptions off)",
    ),
    include_crops: bool | None = Form(None, description="Expert only"),
    extract_pictures: bool | None = Form(
        None, description="true: save each picture's image so exports can include it (any goal but searchable_pdf)"
    ),
    pdf_password: str | None = Form(
        None,
        max_length=MAX_PASSWORD_CHARS,
        description="Only for a password-protected PDF: its password, used once to unlock it (never stored)",
    ),
    field_category: str | None = Form(
        None, max_length=40, description="key_information only: the document type (default general)"
    ),
    custom_field: list[str] | None = Form(
        None, description="key_information only: a field of your own to look for (repeat, up to 20)"
    ),
    idempotency_key: str | None = Header(
        None,
        alias="Idempotency-Key",
        pattern=_IDEMPOTENCY_KEY,
        description="Repeat the same key when retrying the same submission: the first job is returned, not a new one",
    ),
    request: Request = None,  # type: ignore[assignment]  (injected by FastAPI)
    settings: Settings = Depends(get_settings),
    ocr_client: OcrClient = Depends(get_ocr_client),
    store: DocumentStore = Depends(get_store),
    file_store: FileStore = Depends(get_file_store),
    accounts: AccountStore = Depends(get_accounts),
    user: dict = Depends(get_user),
    response: Response = None,  # type: ignore[assignment]  (injected by FastAPI)
) -> ProcessingJobResponse | ProcessDocumentResponse:
    """Validate the options and the upload, then queue the document and answer **202** at once with
    a job to poll (``GET /api/ocr/jobs/{job_id}``). OCR happens later, in the background: the
    dispatcher (services/dispatcher.py) starts queued documents while the user and the platform are
    under their concurrency limits. Uploading never waits for OCR.

    Order matters: option problems are cheap to detect and are reported before the (possibly large)
    upload is read. The upload is streamed to DATA_DIR while it is validated (size, type, magic
    bytes), then its pages and image size are read from the file headers (no page is rendered), and
    only then is it queued. It is kept (with the job) until it expires or is deleted.

    A repeated request with the same Idempotency-Key returns the first job (200 if it has finished,
    202 otherwise) and is not charged again.

    Access control (docs/ACCESS_CONTROL.md), in this order, all before anything is queued:
    simultaneous uploads and declared size (UploadGate, before the body is read) -> signed-in user
    -> per-IP and per-user rate limits -> options and file checks -> page count and image size ->
    one transaction that checks the daily page quota, the user's queue length and the batch limits,
    charges the pages and stores the queued job.
    """
    owner = owner_of(user)
    # 0. Rate limits: cheap, and before the upload is read.
    await admit_ocr_submission(request, user, accounts, settings)
    # 1. Options. Enum values (goal, mode, engine) were already checked by FastAPI.
    if batch_id is not None:
        batch = await store.get_batch(batch_id, owner=owner)
        if batch is None:
            raise PlatformError(404, "batch_not_found", BATCH_GONE)
        goal = ExtractionGoal(batch["goal"])  # one goal for the whole batch
    require_available_goal(goal)
    # Key information: what to look for (a batch's documents use the batch's request).
    fields_wanted = None
    if goal.value == KEY_INFORMATION_GOAL:
        if batch_id is not None:
            fields_wanted = batch.get("field_request") or field_request(None, None)
        else:
            fields_wanted = field_request(field_category, custom_field)
    # Picture options (not expert overrides): they can only turn options on. A batch's documents
    # use the batch's choices, like its goal.
    if batch_id is not None:
        pictures = PictureOptions.from_stored(batch.get("picture_options"))
    else:
        pictures = PictureOptions.from_values(extract_pictures, describe_pictures)
    overrides = ExpertOverrides(
        mode=mode,
        engine=engine,
        # describe_pictures=true is the picture option above; only turning it off is an expert override.
        describe_pictures=False if describe_pictures is False else None,
        include_crops=include_crops,
    )
    if not overrides.is_empty() and not settings.expert_options_enabled:
        raise PlatformError(
            422,
            "expert_options_disabled",
            "Advanced OCR settings are disabled on this server. Choose a goal instead, or set EXPERT_MODE=true on the backend.",
        )
    # 2. The file itself: streamed to disk, validated on the way in.
    validated = await validate_upload(document, settings.max_upload_bytes, file_store)
    stored_as = FsPath(validated.storage_path).relative_to(file_store.root).as_posix()
    try:
        # 2b. A password-protected PDF is unlocked with the user's password (the OCR service takes
        # no password); anything else is left as it is.
        validated = await unlock_if_needed(validated, pdf_password)
        # 3. Pages and image size, read by the server from the file (never taken from the browser).
        pages = await inspect_document(
            validated.storage_path,
            validated.detected_format,
            max_pages=settings.max_pages_per_document,
            max_megapixels=settings.max_image_megapixels,
        )
        job = build_job(
            store, validated, goal, owner,
            user_id=user["id"], stored_as=stored_as, pages=pages, batch_id=batch_id,
            overrides=overrides, field_request=fields_wanted, pictures=pictures,
        )
        # 4. Quota, queue and batch limits, the charge and the queued job: one transaction.
        outcome = await accounts.reserve(
            user_id=user["id"], owner=owner, pages=pages, limits=limits_from(settings),
            job_document=job, idem_key=idempotency_key,
        )
    except BaseException:
        file_store.unlink(stored_as)  # refused before a job existed: keep nothing
        raise
    if outcome.status != "reserved":
        file_store.unlink(stored_as)
        if outcome.status == "existing":  # the first submission's job and file are the ones kept
            existing = await get_job_status(ocr_client, store, outcome.job_id, owner=owner, files=file_store)
            if isinstance(existing, ProcessDocumentResponse):
                response.status_code = 200
            return existing
        raise refusal(outcome, pages, accounts, settings)
    request.app.state.dispatcher.notify()
    return queued_response(job).model_copy(update={"batch_id": batch_id})


def _stored_document(job: dict, settings: Settings) -> StoredDocument:
    error = job.get("error") or {}
    attempts = job.get("attempts", 0)
    return StoredDocument(
        job_id=job["id"],
        filename=job["file"]["name"],
        detected_format=job["file"]["detected_format"],
        size_bytes=job["file"]["size_bytes"],
        goal=job["goal"],
        status=job["status"],
        created_at=job["created_at"],
        expires_at=job["expires_at"],
        pages=job.get("pages"),
        batch_id=job.get("batch_id"),
        started_at=job.get("started_at"),
        completed_at=job.get("completed_at"),
        attempts=attempts,
        error_code=error.get("code") if job["status"] == "failed" else None,
        retryable=job["status"] == "failed"
        and attempts < settings.max_job_attempts
        and bool(job["file"].get("stored_as")),
    )


@router.get("/jobs", response_model=list[StoredDocument], summary="My documents")
async def list_jobs(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> list[StoredDocument]:
    """The user's stored documents, newest first (results not included). Each is deleted
    automatically at ``expires_at``."""
    return [_stored_document(job, settings) for job in await store.list_jobs(owner)]


@router.get(
    "/jobs/{job_id}",
    response_model=ProcessDocumentResponse | ProcessingJobResponse,
    responses={
        202: {"model": ProcessingJobResponse, "description": "Still queued or running; poll again"},
        404: {"description": "Unknown, expired, deleted job, or not started through this platform"},
        502: {"description": "The OCR service could not finish the document"},
    },
    summary="A stored job: its result, or its progress",
)
async def job_status(
    job_id: str = Path(pattern=JOB_ID),
    ocr_client: OcrClient = Depends(get_ocr_client),
    store: DocumentStore = Depends(get_store),
    file_store: FileStore = Depends(get_file_store),
    accounts: AccountStore = Depends(get_accounts),
    owner: str = Depends(get_owner),
    request: Request = None,  # type: ignore[assignment]
    response: Response = None,  # type: ignore[assignment]
) -> ProcessDocumentResponse | ProcessingJobResponse:
    """200 with the finished result (and saved corrections), 202 while the job is queued or
    running, or an error. Also how a reloaded page gets its result back. Reading a job never
    starts OCR work; it only asks the service about a job this user already started."""
    try:
        outcome = await get_job_status(ocr_client, store, job_id, owner=owner, files=file_store)
    finally:
        # Free the job's slot as soon as the job is known to have ended (the poller also does this),
        # unless the service may still be working on it (after a timeout or a restart).
        stored = await store.get_job(job_id, owner=owner)
        if stored is not None and stored["status"] in ("done", "failed"):
            if (stored.get("error") or {}).get("code") not in UNCERTAIN_FAILURES and await accounts.release(job_id):
                request.app.state.dispatcher.notify()
    if isinstance(outcome, ProcessingJobResponse):
        response.status_code = 202
    return outcome


@router.delete(
    "/jobs/{job_id}",
    response_model=DeletedJobResponse,
    responses={
        404: {"description": "Unknown, expired or already deleted job, or not owned by this user"},
    },
    summary="Delete a stored document and its result",
)
async def delete_job(
    job_id: str = Path(pattern=JOB_ID),
    store: DocumentStore = Depends(get_store),
    file_store: FileStore = Depends(get_file_store),
    export_files: ExportFiles = Depends(get_export_files),
    accounts: AccountStore = Depends(get_accounts),
    ai_tasks: AiTaskStore = Depends(get_ai_tasks),
    owner: str = Depends(get_owner),
) -> DeletedJobResponse:
    """Delete the user's job now: its document (result and corrections included) and its stored
    file. Nothing is kept for later recovery. Deleting another user's job answers 404. A document
    still waiting in the queue never reached the OCR service, so its pages are given back."""
    deleted = await store.delete_job(job_id, owner=owner)
    if deleted is None:
        # Already deleted, unknown, or someone else's job: never say which.
        raise PlatformError(404, "job_not_found", JOB_GONE)
    await _forget(deleted, file_store, accounts)
    await forget_exports_of([job_id], owner, store, export_files)
    await ai_tasks.delete_for_jobs([job_id], owner=owner)  # its AI tool results go with it
    return DeletedJobResponse(status="deleted", job_id=job_id)


async def _forget(deleted: dict, file_store: FileStore, accounts: AccountStore) -> None:
    """After a job was deleted: remove its file; refund it if it had not been sent yet."""
    stored_as = (deleted.get("file") or {}).get("stored_as")
    if stored_as:
        file_store.unlink(stored_as)
    if deleted.get("status") == "queued":
        await accounts.refund(deleted["id"])


async def forget_exports_of(job_ids: list[str], owner: str, store: DocumentStore, export_files: ExportFiles) -> None:
    """Deleting a document deletes every ZIP export that contains it (the export and its file)."""
    for export_id in await store.delete_exports_with_jobs(job_ids, owner=owner):
        await asyncio.to_thread(export_files.remove, export_id)


@router.post(
    "/jobs/{job_id}/retry",
    status_code=202,
    response_model=ProcessingJobResponse,
    responses={
        404: {"description": "Unknown, expired or deleted job, or not this user's"},
        409: {"description": "not_retryable (it has not failed) or retry_limit_reached"},
        429: {"description": "retry_too_soon (the service may still be working), queue_full or daily_page_quota_exceeded"},
    },
    summary="Try a failed document again",
)
async def retry_job(
    job_id: str = Path(pattern=JOB_ID),
    request: Request = None,  # type: ignore[assignment]
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    accounts: AccountStore = Depends(get_accounts),
    user: dict = Depends(get_user),
) -> ProcessingJobResponse:
    """Put a failed document back in the queue, with the same file and options. Its pages are not
    charged again (unless they were given back because the OCR service never got it). At most
    MAX_JOB_ATTEMPTS tries in total; repeating the call while it is queued answers 409."""
    owner = owner_of(user)
    job = await store.get_job(job_id, owner=owner)
    if job is None:
        raise PlatformError(404, "job_not_found", JOB_GONE)
    outcome = await accounts.retry(job_id=job_id, user_id=user["id"], owner=owner, limits=limits_from(settings))
    if outcome.status != "reserved":
        raise refusal(outcome, job.get("pages") or 1, accounts, settings)
    request.app.state.dispatcher.notify()
    return queued_response(job).model_copy(update={"batch_id": job.get("batch_id")})


# ── batches ───────────────────────────────────────────────────────────────────

BATCH_GONE = "This batch no longer exists (it was deleted, or it expired)."


@router.post("/batches", status_code=201, response_model=BatchSummary, summary="Start a batch")
async def create_batch(
    body: BatchCreateRequest,
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    user: dict = Depends(get_user),
) -> BatchSummary:
    """A batch groups up to MAX_FILES_PER_BATCH documents that share one goal. Upload each file
    with ``POST /api/ocr/process`` and ``batch_id``; follow progress with ``GET /api/ocr/batches/{id}``."""
    require_available_goal(body.goal)
    fields_wanted = (
        field_request(body.field_category, body.custom_fields) if body.goal.value == KEY_INFORMATION_GOAL else None
    )
    pictures = PictureOptions.from_values(body.extract_pictures, body.describe_pictures)
    if body.planned_documents > settings.max_files_per_batch:
        raise PlatformError(
            422,
            "batch_limit_exceeded",
            f"A batch may have at most {settings.max_files_per_batch} documents.",
            details={"limit": settings.max_files_per_batch, "unit": "documents", "current": body.planned_documents,
                     "kind": "batch_files"},
        )
    batch = store.new_batch(
        uuid.uuid4().hex,
        owner=owner_of(user),
        user_id=user["id"],
        goal=body.goal.value,
        planned_documents=body.planned_documents,
        uploads_finished=False,
        **({"field_request": fields_wanted} if fields_wanted is not None else {}),
        **({"picture_options": pictures.stored()} if not pictures.is_empty() else {}),
        **({"part": {"number": body.part_number, "count": body.part_count}} if body.part_number else {}),
    )
    await store.create_batch(batch)
    return _batch_summary(batch, [])


@router.get("/batches", response_model=list[BatchSummary], summary="My batches")
async def list_batches(
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> list[BatchSummary]:
    return [
        _batch_summary(batch, await store.batch_jobs(batch["id"], owner=owner))
        for batch in await store.list_batches(owner)
    ]


@router.get(
    "/batches/{batch_id}",
    response_model=BatchDetail,
    responses={404: {"description": "Unknown, expired or deleted batch, or not this user's"}},
    summary="A batch's progress and documents",
)
async def get_batch(
    batch_id: str = Path(pattern=JOB_ID),
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> BatchDetail:
    """Counts by status and every document (no results: open a finished one with
    ``GET /api/ocr/jobs/{job_id}``). Cheap enough to poll every few seconds."""
    batch = await store.get_batch(batch_id, owner=owner)
    if batch is None:
        raise PlatformError(404, "batch_not_found", BATCH_GONE)
    jobs = await store.batch_jobs(batch_id, owner=owner)
    return BatchDetail(
        **_batch_summary(batch, jobs).model_dump(), items=[_stored_document(job, settings) for job in jobs]
    )


@router.post(
    "/batches/{batch_id}/uploads-finished",
    response_model=BatchSummary,
    responses={404: {"description": "Unknown, expired or deleted batch, or not this user's"}},
    summary="Say that no more files will be added",
)
async def finish_batch_uploads(
    batch_id: str = Path(pattern=JOB_ID),
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> BatchSummary:
    """The browser calls this after its last upload (some files may have been refused), so the
    batch counts as finished once the documents it really has are done."""
    batch = await store.finish_batch_uploads(batch_id, owner=owner)
    if batch is None:
        raise PlatformError(404, "batch_not_found", BATCH_GONE)
    return _batch_summary(batch, await store.batch_jobs(batch_id, owner=owner))


@router.delete("/batches", response_model=ClearedBatchesResponse, summary="Clear my batch history")
async def clear_batch_history(
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> ClearedBatchesResponse:
    """Removes every *finished* batch from the user's batch list. Their documents are kept (they
    stay in "My documents", no longer grouped); batches still uploading or processing stay listed."""
    finished = [
        batch["id"]
        for batch in await store.list_batches(owner)
        if _batch_summary(batch, await store.batch_jobs(batch["id"], owner=owner)).finished
    ]
    return ClearedBatchesResponse(cleared=await store.clear_batches(finished, owner=owner))


@router.delete(
    "/batches/{batch_id}",
    response_model=DeletedJobResponse,
    responses={404: {"description": "Unknown, expired or already deleted batch, or not this user's"}},
    summary="Delete a batch and all its documents",
)
async def delete_batch(
    batch_id: str = Path(pattern=JOB_ID),
    store: DocumentStore = Depends(get_store),
    file_store: FileStore = Depends(get_file_store),
    export_files: ExportFiles = Depends(get_export_files),
    accounts: AccountStore = Depends(get_accounts),
    ai_tasks: AiTaskStore = Depends(get_ai_tasks),
    owner: str = Depends(get_owner),
) -> DeletedJobResponse:
    deleted = await store.delete_batch(batch_id, owner=owner)
    if deleted is None:
        raise PlatformError(404, "batch_not_found", BATCH_GONE)
    for job in deleted:
        await _forget(job, file_store, accounts)
    await forget_exports_of([job["id"] for job in deleted], owner, store, export_files)
    await ai_tasks.delete_for_jobs([job["id"] for job in deleted], owner=owner)
    return DeletedJobResponse(status="deleted", job_id=batch_id)


def _batch_summary(batch: dict, jobs: list[dict]) -> BatchSummary:
    counts = BatchCounts()
    for job in jobs:
        setattr(counts, job["status"], getattr(counts, job["status"]) + 1)
    expected = len(jobs) if batch.get("uploads_finished") else max(batch["planned_documents"], len(jobs))
    return BatchSummary(
        batch_id=batch["id"],
        goal=batch["goal"],
        planned_documents=batch["planned_documents"],
        documents=len(jobs),
        pages=sum(job.get("pages") or 0 for job in jobs),
        size_bytes=sum(job["file"]["size_bytes"] for job in jobs),
        counts=counts,
        finished=counts.done + counts.failed >= expected,
        created_at=batch["created_at"],
        expires_at=batch["expires_at"],
        part_number=(batch.get("part") or {}).get("number"),
        part_count=(batch.get("part") or {}).get("count"),
    )


@router.get(
    "/jobs/{job_id}/file",
    response_class=FileResponse,
    responses={404: {"description": "Unknown, expired or deleted job, or not this user's"}},
    summary="The original uploaded file",
)
async def job_file(
    job_id: str = Path(pattern=JOB_ID),
    store: DocumentStore = Depends(get_store),
    file_store: FileStore = Depends(get_file_store),
    owner: str = Depends(get_owner),
) -> FileResponse:
    """The document exactly as uploaded (for the preview and the searchable PDF after a reload)."""
    job = await store.get_job(job_id, owner=owner)
    path = file_store.path_of(job["file"]["stored_as"]) if job and job["file"].get("stored_as") else None
    if path is None:
        raise PlatformError(404, "job_not_found", JOB_GONE)
    return FileResponse(
        path,
        media_type=CANONICAL_MEDIA_TYPES.get(job["file"]["detected_format"], "application/octet-stream"),
        filename=job["file"]["name"],
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.put(
    "/jobs/{job_id}/corrections",
    status_code=204,
    responses={
        404: {"description": "Unknown, expired, unfinished or deleted job, or not this user's"},
        422: {"description": "Badly formed corrections"},
    },
    summary="Save the user's corrections",
)
async def save_corrections(
    body: CorrectionsRequest,
    job_id: str = Path(pattern=JOB_ID),
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> Response:
    """Replaces the job's corrections ("page:element" -> corrected text). The original OCR
    result is never changed; corrections are stored next to it and deleted with it."""
    for key, text in body.corrections.items():
        if not _CORRECTION_KEY.fullmatch(key) or len(text) > MAX_CORRECTION_CHARS:
            raise PlatformError(422, "invalid_request", "Corrections must map page:element to text.")
    if not await store.save_corrections(job_id, owner=owner, corrections=body.corrections):
        raise PlatformError(404, "job_not_found", JOB_GONE)
    return Response(status_code=204)


@router.get(
    "/media/{job_id}/{filename}",
    response_class=RawResponse,
    responses={
        200: {"content": {"image/png": {}}, "description": "The picture crop"},
        404: {"description": "Not a result returned by this platform, or the image no longer exists"},
    },
    summary="A picture found in a document",
)
async def media(
    job_id: str = Path(pattern=JOB_ID_PATTERN),
    filename: str = Path(pattern=FILENAME_PATTERN),
    ocr_client: OcrClient = Depends(get_ocr_client),
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> RawResponse:
    """Proxies ``/media/{job_id}/{filename}`` from the OCR service with the platform's API key, so
    the key never reaches the browser. Only for results this platform returned to this user."""
    document = await store.find_by_result_job(job_id, owner=owner)
    if not document:
        raise PlatformError(404, "media_not_found", "This image is not available.")
    data = await picture(ocr_client, store, document["id"], job_id, filename)
    return RawResponse(
        content=data,
        media_type="image/png",
        headers={
            "Cache-Control": "private, no-store",  # a crop of the user's document: never kept on disk
            "X-Content-Type-Options": "nosniff",
        },
    )
