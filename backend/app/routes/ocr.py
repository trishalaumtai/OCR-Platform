from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile

from ..config import Settings
from ..dependencies import get_ocr_client, get_settings
from ..errors import PlatformError
from ..schemas.ocr_service import Engine, Mode
from ..schemas.platform import (
    ExpertOverrides,
    ExtractionGoal,
    MockScenario,
    OcrCapabilities,
    ProcessDocumentResponse,
)
from ..services.document_processing import process_document
from ..services.file_service import SUPPORTED_EXTENSIONS, validate_upload
from ..services.mock_ocr import scenario_catalogue
from ..services.ocr_client import OcrClient
from ..services.processing_policy import DEFAULT_GOAL, goal_catalogue

router = APIRouter(prefix="/ocr", tags=["ocr"])

_ERROR_RESPONSES = {
    413: {"description": "File larger than MAX_UPLOAD_MB"},
    422: {
        "description": "Unsupported, empty, mislabelled or damaged file, invalid option, "
        "or expert options / mock scenario while they are not available"
    },
    501: {"description": "Live mode: the OCR service queued the document as an async job (not supported yet)"},
    502: {"description": "The OCR service failed (or a simulated failure in mock mode)"},
    503: {"description": "Live mode without OCR_SERVICE_URL, or the service is unreachable"},
    504: {"description": "The OCR service timed out"},
}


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
    response_model=ProcessDocumentResponse,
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
) -> ProcessDocumentResponse:
    """Validate the options, then the upload, decide the OCR options from the goal, and run the OCR
    integration layer.

    Order matters: option problems are cheap to detect and are reported before the (possibly large)
    upload is read, and nothing reaches the OCR client until both are valid.

    In mock mode the response is a predefined sample (``simulated: true``), not a recognition of this file.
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
    # 2. The file itself.
    validated = await validate_upload(document, settings.max_upload_bytes)
    # 3. OCR (mock or live, chosen at startup).
    return await process_document(ocr_client, validated, goal, overrides, mock_scenario)
