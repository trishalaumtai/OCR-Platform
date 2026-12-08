"""FastAPI application factory.

Run in development (from the backend/ directory):

    .venv/bin/uvicorn app.main:app --reload --port 8000

Swagger UI: http://localhost:8000/docs

Startup does three things (see docs/DATABASE.md): it prepares DATA_DIR, applies the
Alembic migrations, and starts the retention sweeper plus a one-off reconciliation of
jobs left "processing" by a restart.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .config import Settings
from .db.database import Database, run_migrations
from .db.repository import UserRepository
from .errors import register_error_handlers
from .routes import assistant, health, ocr
from .services.llm import build_llm_client
from .services.llm.base import LlmClient
from .services.ocr_client import OcrClient, build_ocr_client
from .services.retention import RetentionSweeper
from .services.reconciliation import reconcile_processing_jobs
from .storage.files import FileStore

API_PREFIX = "/api"

_UNSET = object()


def create_app(
    settings: Settings | None = None,
    ocr_client: OcrClient | None = None,
    llm_client: LlmClient | None | object = _UNSET,
) -> FastAPI:
    """Build the app. Tests pass their own ``settings``/``ocr_client``; production uses the environment."""
    settings = settings or Settings()

    database = Database(settings)
    file_store = FileStore(settings.data_dir)
    file_store.prepare()
    if settings.database_migrate_on_startup:
        run_migrations(database.url)
    repository = UserRepository(database.session_factory, retention_seconds=settings.retention_hours * 3600)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        sweeper = RetentionSweeper(app.state.repository, app.state.file_store, app.state.database, settings)
        reconciliation = asyncio.create_task(
            reconcile_processing_jobs(
                app.state.ocr_client,
                app.state.repository,
                service_ttl_seconds=settings.ocr_service_job_ttl_seconds,
            )
        )
        sweep_task = asyncio.create_task(sweeper.run_forever()) if settings.sweeper_enabled else None
        try:
            yield
        finally:
            reconciliation.cancel()
            tasks = [reconciliation]
            if sweep_task is not None:
                sweep_task.cancel()
                tasks.append(sweep_task)
            await asyncio.gather(*tasks, return_exceptions=True)
            await app.state.database.dispose()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=__version__,
        description=(
            "Platform backend for the OCR web prototype. "
            f"OCR integration mode: **{settings.ocr_mode}**."
        ),
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.database = database
    app.state.file_store = file_store
    app.state.repository = repository
    app.state.ocr_client = ocr_client or build_ocr_client(settings)
    app.state.llm_client = build_llm_client(settings) if llm_client is _UNSET else llm_client

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )
    register_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(ocr.router, prefix=API_PREFIX)
    app.include_router(assistant.router, prefix=API_PREFIX)

    log = logging.getLogger(__name__)
    log.info(
        "platform started",
        extra={"ocr_mode": settings.ocr_mode, "live_configured": settings.live_service_configured,
               "database": database.engine.dialect.name, "data_dir": str(settings.data_dir)},
    )
    if not settings.ocr_mock_mode and not settings.live_service_configured:
        # Start anyway (health and options still work), but make the misconfiguration obvious.
        # Every /ocr/process request will fail with 503 live_service_not_configured.
        log.warning(
            "OCR_MOCK_MODE=false but OCR_SERVICE_URL is not set: document processing will fail "
            "until OCR_SERVICE_URL is configured or OCR_MOCK_MODE=true"
        )
    if settings.llm_mode == "live" and not settings.llm_model:
        log.warning("LLM_MOCK_MODE=false but LLM_MODEL is not set: the AI assistant will report unavailable")
    log.info("assistant configured", extra={"llm_mode": settings.llm_mode, "llm_model": settings.llm_model or None})
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    s = Settings()
    uvicorn.run("app.main:app", host=s.app_host, port=s.app_port, reload=s.app_env == "development")
