from __future__ import annotations

import uuid
from pathlib import Path as FsPath

from fastapi import APIRouter, Depends, File, Form, Path, Response, UploadFile
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel

from ..config import Settings
from ..db.repository import FileDraft, UserRepository
from ..dependencies import get_current_user, get_file_store, get_ocr_client, get_repository, get_settings
from ..errors import PlatformError
from ..schemas.ocr_service import Engine, Mode
from ..schemas.platform import (
    ExpertOverrides,
    ExtractionGoal,
    MockScenario,
    OcrCapabilities,
    ProcessDocumentResponse,
    ProcessingJobResponse,
)
from ..services.document_processing import get_job_status, process_document
from ..services.file_service import SUPPORTED_EXTENSIONS, validate_upload
from ..services.media import FILENAME_PATTERN, JOB_ID_PATTERN
from ..services.mock_ocr import scenario_catalogue
from ..services.ocr_client import OcrClient
from ..services.processing_policy import DEFAULT_GOAL, goal_catalogue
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
    503: {"description": "Live mode without OCR_SERVICE_URL, or the service is unreachable"},
    504: {"description": "The OCR service timed out"},
}


class DeletedJobResponse(BaseModel):
    """The job was soft-deleted; it stays recoverable for the grace window (see docs/DATABASE.md)."""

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
    settings: Settings = Depends(get_settings),
    ocr_client: OcrClient = Depends(get_ocr_client),
    repository: UserRepository = Depends(get_repository),
    file_store: FileStore = Depends(get_file_store),
    user=Depends(get_current_user),  # noqa: ANN001
    response: Response = None,  # type: ignore[assignment]  (injected by FastAPI)
) -> ProcessDocumentResponse | ProcessingJobResponse:
    """Validate the options, then the upload, decide the OCR options from the goal, and run the OCR
    integration layer.

    Order matters: option problems are cheap to detect and are reported before the (possibly large)
    upload is read, and nothing reaches the OCR client until both are valid. The upload is streamed
    to DATA_DIR while it is validated and stays there under the retention window.

    In mock mode the response is a predefined sample (``simulated: true``), not a recognition of this file.
    Long documents answer HTTP 202 with a job to poll (``GET /api/ocr/jobs/{job_id}``).
    """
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
    file = _file_draft(validated, file_store)
    # 3. OCR (mock or live, chosen at startup), with the job persisted in the repository.
    outcome = await process_document(
        ocr_client, validated, goal, repository, user.id, overrides=overrides, mock_scenario=mock_scenario, file=file
    )
    if isinstance(outcome, ProcessingJobResponse):
        response.status_code = 202
    return outcome


def _file_draft(validated, file_store: FileStore) -> FileDraft:  # noqa: ANN001
    """Metadata for the stored upload, for the files table. The bytes stay on disk."""
    relative = FsPath(validated.storage_path).relative_to(file_store.root).as_posix()
    return FileDraft(
        id=uuid.uuid4(),
        kind="upload",
        sha256=validated.sha256,
        size_bytes=validated.size_bytes,
        storage_path=relative,
    )


@router.get(
    "/jobs/{job_id}",
    response_model=ProcessDocumentResponse | ProcessingJobResponse,
    responses={
        202: {"model": ProcessingJobResponse, "description": "Still queued or running; poll again"},
        404: {"description": "Unknown, expired, deleted job, or not started through this platform"},
        502: {"description": "The OCR service could not finish the document"},
    },
    summary="Status of a background job",
)
async def job_status(
    job_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,100}$"),
    ocr_client: OcrClient = Depends(get_ocr_client),
    repository: UserRepository = Depends(get_repository),
    user=Depends(get_current_user),  # noqa: ANN001
    response: Response = None,  # type: ignore[assignment]
) -> ProcessDocumentResponse | ProcessingJobResponse:
    """200 with the finished result, 202 while the job is queued or running, or an error."""
    outcome = await get_job_status(ocr_client, repository, job_id, user_id=user.id)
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
    job_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,100}$"),
    repository: UserRepository = Depends(get_repository),
    user=Depends(get_current_user),  # noqa: ANN001
) -> DeletedJobResponse:
    """Soft-delete the job the user owns: it disappears from all queries immediately, the sweeper
    purges it (rows and stored file) once the delete grace window has passed, so an accidental
    deletion is still recoverable by an operator. Deleting another user's job answers 404."""
    deleted = await repository.soft_delete_job(job_id, user.id)
    if not deleted:
        # Already deleted, unknown, expired, or someone else's job: never say which.
        raise PlatformError(404, "job_not_found", "This processing job no longer exists. Please process the document again.")
    return DeletedJobResponse(status="deleted", job_id=job_id)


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
    repository: UserRepository = Depends(get_repository),
    user=Depends(get_current_user),  # noqa: ANN001
) -> RawResponse:
    """Proxies ``/media/{job_id}/{filename}`` from the OCR service with the platform's API key, so
    the key never reaches the browser. Only for results this platform returned to this user. In
    mock mode every picture is the same striped placeholder (the sample results have no real images)."""
    if not await repository.find_by_service_job(job_id, owner_id=user.id):
        raise PlatformError(404, "media_not_found", "This image is not available.")
    data = await ocr_client.fetch_media(job_id, filename)
    return RawResponse(
        content=data,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "X-Simulated": "true" if settings.ocr_mock_mode else "false",
        },
    )
