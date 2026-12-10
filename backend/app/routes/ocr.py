from __future__ import annotations

import asyncio
import re
from pathlib import Path as FsPath

from fastapi import APIRouter, Depends, File, Form, Header, Path, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel

from ..config import Settings
from ..dependencies import get_accounts, get_file_store, get_ocr_client, get_owner, get_settings, get_store, get_user
from ..errors import PlatformError
from ..schemas.ocr_service import Engine, Mode
from ..schemas.platform import (
    ExpertOverrides,
    ExtractionGoal,
    MockScenario,
    OcrCapabilities,
    CorrectionsRequest,
    ProcessDocumentResponse,
    ProcessingJobResponse,
    StoredDocument,
)
from ..services.document_processing import JOB_GONE, get_job_status, process_document
from ..services.file_service import CANONICAL_MEDIA_TYPES, SUPPORTED_EXTENSIONS, validate_upload
from ..services.media import FILENAME_PATTERN, JOB_ID_PATTERN
from ..services.identity import owner_of
from ..services.limits import admit_ocr_submission, limits_from, refusal
from ..services.mock_ocr import scenario_catalogue
from ..services.page_count import count_pages
from ..services.ocr_client import OcrClient
from ..services.processing_policy import DEFAULT_GOAL, goal_catalogue
from ..storage.accounts import AccountStore
from ..storage.documents import DocumentStore
from ..storage.files import FileStore

router = APIRouter(prefix="/ocr", tags=["ocr"])

_ERROR_RESPONSES = {
    413: {"description": "File larger than MAX_UPLOAD_MB"},
    422: {
        "description": "Unsupported, empty, mislabelled or damaged file, invalid option, "
        "or expert options / mock scenario while they are not available"
    },
    202: {"model": ProcessingJobResponse, "description": "Long document: processing continues in the background; poll poll_url"},
    502: {"description": "The OCR service failed (or a simulated failure in mock mode)"},
    401: {"description": "Not signed in (auth_required)"},
    403: {"description": "Account disabled, or a request from a page that is not allowed"},
    429: {
        "description": "ip_rate_limited, user_rate_limited, daily_page_quota_exceeded, "
        "active_job_limit_exceeded or service_busy (with Retry-After and details)"
    },
    503: {"description": "Live mode without OCR_SERVICE_URL, or the service is unreachable"},
    504: {"description": "The OCR service timed out"},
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
        ocr_mode=settings.ocr_mode,
        supported_extensions=list(SUPPORTED_EXTENSIONS),
        max_upload_mb=settings.max_upload_mb,
        goals=goal_catalogue(),
        default_goal=DEFAULT_GOAL,
        expert_mode=settings.expert_options_enabled,
        modes=list(Mode) if settings.expert_options_enabled else [],
        engines=list(Engine) if settings.expert_options_enabled else [],
        mock_scenarios=scenario_catalogue() if settings.mock_scenarios_enabled else [],
        processing_timeout_seconds=settings.ocr_request_timeout,
        retention_hours=settings.retention_hours,
    )


@router.post(
    "/process",
    response_model=ProcessDocumentResponse | ProcessingJobResponse,
    responses=_ERROR_RESPONSES,
    summary="Process one document",
)
async def process(
    document: UploadFile = File(..., description="PDF, JPG/JPEG, PNG, BMP, TIF/TIFF or WebP"),
    goal: ExtractionGoal = Form(DEFAULT_GOAL, description="What the client wants from the document"),
    mock_scenario: MockScenario | None = Form(
        None, description="Development only (mock mode + APP_ENV=development): which predefined result to return"
    ),
    mode: Mode | None = Form(None, description="Expert only"),
    engine: Engine | None = Form(None, description="Expert only"),
    describe_pictures: bool | None = Form(None, description="Expert only"),
    include_crops: bool | None = Form(None, description="Expert only"),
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
) -> ProcessDocumentResponse | ProcessingJobResponse:
    """Validate the options, then the upload, decide the OCR options from the goal, and run the OCR
    integration layer.

    Order matters: option problems are cheap to detect and are reported before the (possibly large)
    upload is read, and nothing reaches the OCR client until both are valid. The upload is streamed
    to DATA_DIR while it is validated and kept (with the job) until it expires or is deleted.

    In mock mode the response is a predefined sample (``simulated: true``), not a recognition of this file.
    Long documents answer HTTP 202 with a job to poll (``GET /api/ocr/jobs/{job_id}``).

    Access control (docs/ACCESS_CONTROL.md), in this order, all before the OCR client is called:
    signed-in user (dependency) -> per-IP and per-user rate limits -> options and file checks ->
    page count read from the file -> one transaction that checks the daily page quota and the
    active-job caps, charges the pages, takes a slot and stores the job.
    """
    owner = owner_of(user)
    # 0. Rate limits: cheap, and before the upload is read.
    await admit_ocr_submission(request, user, accounts, settings)
    # 1. Options. Enum values (goal, mode, engine, mock_scenario) were already checked by FastAPI.
    overrides = ExpertOverrides(
        mode=mode, engine=engine, describe_pictures=describe_pictures, include_crops=include_crops
    )
    if not overrides.is_empty() and not settings.expert_options_enabled:
        raise PlatformError(
            422,
            "expert_options_disabled",
            "Advanced OCR settings are disabled on this server. Choose a goal instead, or set EXPERT_MODE=true on the backend.",
        )
    if mock_scenario is not None and not settings.mock_scenarios_enabled:
        raise PlatformError(
            422,
            "mock_scenario_unavailable",
            "Mock scenarios are a development tool and are not available on this server "
            "(they need OCR_MOCK_MODE=true and APP_ENV=development).",
        )
    # 2. The file itself: streamed to disk, validated on the way in.
    validated = await validate_upload(document, settings.max_upload_bytes, file_store)
    stored_as = FsPath(validated.storage_path).relative_to(file_store.root).as_posix()
    reserved: list[str] = []
    try:
        # 3. What it will cost, counted by the server (never taken from the browser).
        pages = await count_pages(validated.storage_path, validated.detected_format)

        async def reserve(job: dict) -> None:
            job["pages"] = pages
            outcome = await accounts.reserve(
                user_id=user["id"], owner=owner, pages=pages, limits=limits_from(settings),
                job_document=job, idem_key=idempotency_key,
            )
            if outcome.status == "existing":
                raise _SameRequest(outcome.job_id)
            if outcome.status != "reserved":
                raise refusal(outcome, pages, accounts, settings)
            reserved.append(job["id"])

        # 4. OCR (mock or live, chosen at startup). Nothing reaches the client unless reserve() succeeded.
        outcome = await process_document(
            ocr_client, validated, goal, store, owner,
            stored_as=stored_as, overrides=overrides, mock_scenario=mock_scenario,
            reserve=reserve, on_service_job=accounts.set_slot_service_job,
        )
    except _SameRequest as same:
        file_store.unlink(stored_as)  # the first submission's file is the one kept
        outcome = await get_job_status(ocr_client, store, same.job_id, owner=owner)
    except PlatformError as error:
        if not reserved:
            file_store.unlink(stored_as)  # refused before a job existed: keep nothing
        elif error.not_dispatched:
            await accounts.refund(reserved[0])  # the OCR service never got it: pages and slot back
        elif error.code != "ocr_service_timeout":
            # The service answered (or the job is gone): it is not running for this request any more.
            # After a timeout it may still be working, so the slot stays taken until the job poller
            # frees it (OCR_REQUEST_TIMEOUT + 60 s after the job started).
            await accounts.release(reserved[0])
        raise
    except asyncio.CancelledError:
        raise  # the request was abandoned mid-call: the service may still be working; the poller frees the slot
    except Exception:
        if reserved:
            await accounts.release(reserved[0])
        else:
            file_store.unlink(stored_as)
        raise
    else:
        if reserved and isinstance(outcome, ProcessDocumentResponse):
            await accounts.release(reserved[0])  # finished: the slot is free again
    if isinstance(outcome, ProcessingJobResponse):
        response.status_code = 202
    return outcome


@router.get("/jobs", response_model=list[StoredDocument], summary="My documents")
async def list_jobs(
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> list[StoredDocument]:
    """This browser's stored documents, newest first (results not included). Each is deleted
    automatically at ``expires_at``."""
    return [
        StoredDocument(
            job_id=job["id"],
            filename=job["file"]["name"],
            detected_format=job["file"]["detected_format"],
            size_bytes=job["file"]["size_bytes"],
            goal=job["goal"],
            status=job["status"],
            simulated=job["simulated"],
            created_at=job["created_at"],
            expires_at=job["expires_at"],
        )
        for job in await store.list_jobs(owner)
    ]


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
    accounts: AccountStore = Depends(get_accounts),
    owner: str = Depends(get_owner),
    response: Response = None,  # type: ignore[assignment]
) -> ProcessDocumentResponse | ProcessingJobResponse:
    """200 with the finished result (and saved corrections), 202 while the job is queued or
    running, or an error. Also how a reloaded page gets its result back. Reading a job never
    starts OCR work; it only asks the service about a job this user already started."""
    try:
        outcome = await get_job_status(ocr_client, store, job_id, owner=owner)
    finally:
        # Free the job's slot as soon as the job is known to have ended (the poller also does this).
        stored = await store.get_job(job_id, owner=owner)
        if stored is not None and stored["status"] != "processing":
            await accounts.release(job_id)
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
    owner: str = Depends(get_owner),
) -> DeletedJobResponse:
    """Delete the user's job now: its document (result and corrections included) and its stored
    file. Nothing is kept for later recovery. Deleting another user's job answers 404."""
    deleted = await store.delete_job(job_id, owner=owner)
    if deleted is None:
        # Already deleted, unknown, or someone else's job: never say which.
        raise PlatformError(404, "job_not_found", JOB_GONE)
    stored_as = (deleted.get("file") or {}).get("stored_as")
    if stored_as:
        file_store.unlink(stored_as)
    return DeletedJobResponse(status="deleted", job_id=job_id)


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
        200: {"content": {"image/png": {}}, "description": "The picture crop (a placeholder in mock mode)"},
        404: {"description": "Not a result returned by this platform, or the image no longer exists"},
    },
    summary="A picture found in a document",
)
async def media(
    job_id: str = Path(pattern=JOB_ID_PATTERN),
    filename: str = Path(pattern=FILENAME_PATTERN),
    settings: Settings = Depends(get_settings),
    ocr_client: OcrClient = Depends(get_ocr_client),
    store: DocumentStore = Depends(get_store),
    owner: str = Depends(get_owner),
) -> RawResponse:
    """Proxies ``/media/{job_id}/{filename}`` from the OCR service with the platform's API key, so
    the key never reaches the browser. Only for results this platform returned to this user. In
    mock mode every picture is the same striped placeholder (the sample results have no real images)."""
    if not await store.find_by_result_job(job_id, owner=owner):
        raise PlatformError(404, "media_not_found", "This image is not available.")
    data = await ocr_client.fetch_media(job_id, filename)
    return RawResponse(
        content=data,
        media_type="image/png",
        headers={
            "Cache-Control": "private, no-store",  # a crop of the user's document: never kept on disk
            "X-Content-Type-Options": "nosniff",
            "X-Simulated": "true" if settings.ocr_mock_mode else "false",
        },
    )
