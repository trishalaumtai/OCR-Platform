from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import __version__
from ..config import Settings
from ..dependencies import get_settings
from ..schemas.platform import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Platform backend health")
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Reports whether this backend is up and how it is configured. It does not contact the OCR service
    and never includes the URL or API key, only whether they are set."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=__version__,
        environment=settings.app_env,
        ocr_mode=settings.ocr_mode,
        live_service_configured=settings.live_service_configured,
        live_service_auth_configured=settings.api_key_configured,
    )
