"""FastAPI application factory.

Run in development (from the backend/ directory):

    .venv/bin/uvicorn app.main:app --reload --port 8000

Swagger UI: http://localhost:8000/docs
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .config import Settings
from .errors import register_error_handlers
from .routes import health, ocr
from .services.ocr_client import OcrClient, build_ocr_client

API_PREFIX = "/api"


def create_app(settings: Settings | None = None, ocr_client: OcrClient | None = None) -> FastAPI:
    """Build the app. Tests pass their own ``settings``/``ocr_client``; production uses the environment."""
    settings = settings or Settings()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=__version__,
        description=(
            "Platform backend for the OCR web prototype. "
            f"OCR integration mode: **{settings.ocr_mode}**."
        ),
    )
    app.state.settings = settings
    app.state.ocr_client = ocr_client or build_ocr_client(settings)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    register_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(ocr.router, prefix=API_PREFIX)

    log = logging.getLogger(__name__)
    log.info("platform started", extra={"ocr_mode": settings.ocr_mode, "live_configured": settings.live_service_configured})
    if not settings.ocr_mock_mode and not settings.live_service_configured:
        # Start anyway (health and options still work), but make the misconfiguration obvious.
        # Every /ocr/process request will fail with 503 live_service_not_configured.
        log.warning(
            "OCR_MOCK_MODE=false but OCR_SERVICE_URL is not set: document processing will fail "
            "until OCR_SERVICE_URL is configured or OCR_MOCK_MODE=true"
        )
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    s = Settings()
    uvicorn.run("app.main:app", host=s.app_host, port=s.app_port, reload=s.app_env == "development")
