from __future__ import annotations

import time

import httpx
from fastapi import APIRouter, Depends, Request

from .. import __version__
from ..config import Settings
from ..dependencies import get_settings
from ..schemas.platform import HealthResponse

router = APIRouter(tags=["health"])

_PROBE_TTL_SECONDS = 10.0
_probe_cache: dict[str, tuple[float, str]] = {}


async def probe_ocr_service(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """The OCR service's own ``GET /health`` (no key needed): ready, degraded or unreachable
    (not_configured without OCR_SERVICE_URL). Cached for a few seconds so a page polling
    /api/health cannot flood the service."""
    if not settings.live_service_configured:
        return "not_configured"
    cached = _probe_cache.get(settings.ocr_service_url)
    if cached and time.monotonic() - cached[0] < _PROBE_TTL_SECONDS:
        return cached[1]
    try:
        async with httpx.AsyncClient(base_url=settings.ocr_service_url, timeout=3, transport=transport) as client:
            response = await client.get("/health")
        state = "unreachable"
        if response.status_code == 200:
            state = "ready" if response.json().get("status") == "ok" else "degraded"
    except (httpx.RequestError, ValueError):
        state = "unreachable"
    _probe_cache[settings.ocr_service_url] = (time.monotonic(), state)
    return state


@router.get("/health", response_model=HealthResponse, summary="Platform backend health")
async def health(request: Request, settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Reports whether this backend is up and how it is configured. It also asks the OCR service
    whether it is up (its public /health). It never includes the URL or API key, only whether they are set."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=__version__,
        environment=settings.app_env,
        live_service_configured=settings.live_service_configured,
        live_service_auth_configured=settings.api_key_configured,
        # Same connection as the OCR client (tests give it a fake service's transport).
        ocr_service=await probe_ocr_service(settings, getattr(request.app.state.ocr_client, "transport", None)),
    )
