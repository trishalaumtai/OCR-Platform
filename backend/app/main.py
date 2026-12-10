"""FastAPI application factory.

Run in development (from the backend/ directory):

    .venv/bin/uvicorn app.main:app --reload --port 8000

Swagger UI: http://localhost:8000/docs

Run uvicorn with ``--no-proxy-headers``: the app decides itself which forwarding headers to trust
(TRUSTED_PROXY_IPS, services/identity.py), so a client cannot fake its address for rate limits.

Startup (see docs/DATABASE.md) prepares DATA_DIR and the SQLite document store, then runs two
background tasks: the job poller (stores results of long documents, also after a restart, and frees
active-job slots) and the retention sweeper (deletes every job and its file after RETENTION_HOURS).
Sign-in, rate limits and quotas: docs/ACCESS_CONTROL.md.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .config import Settings
from .errors import PlatformError, register_error_handlers
from .routes import assistant, auth, health, ocr
from .services.identity import check_origin
from .services.llm import build_llm_client
from .services.llm.base import LlmClient
from .services.ocr_client import OcrClient, build_ocr_client
from .services.job_poller import run_job_poller
from .services.retention import RetentionSweeper
from .storage.accounts import AccountStore
from .storage.documents import DocumentStore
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

    file_store = FileStore(settings.data_dir)
    file_store.prepare()
    store = DocumentStore(settings.resolved_database_path, retention_seconds=settings.retention_hours * 3600)
    store.prepare()
    accounts = AccountStore(settings.resolved_database_path)  # same file: reservations store the job in one transaction
    accounts.prepare()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # A restart ends every synchronous request of the previous run: say so now, not minutes later.
        interrupted = await app.state.store.fail_interrupted()
        if interrupted:
            logging.getLogger(__name__).info("interrupted jobs failed at startup", extra={"count": interrupted})
        tasks = []
        if settings.job_poller_enabled:
            tasks.append(
                asyncio.create_task(run_job_poller(app.state.ocr_client, app.state.store, settings, app.state.accounts))
            )
        if settings.sweeper_enabled:
            sweeper = RetentionSweeper(app.state.store, app.state.file_store, settings, app.state.accounts)
            tasks.append(asyncio.create_task(sweeper.run_forever()))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            app.state.store.close()
            app.state.accounts.close()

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
    app.state.file_store = file_store
    app.state.store = store
    app.state.accounts = accounts
    app.state.ocr_client = ocr_client or build_ocr_client(settings)
    app.state.llm_client = build_llm_client(settings) if llm_client is _UNSET else llm_client

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        # Credentials: the browser sends its anonymous session cookie (services/identity.py).
        # Safe because allow_origins is an explicit list, never "*".
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )
    @app.middleware("http")
    async def refuse_cross_site_writes(request: Request, call_next):
        # Runs inside CORS handling. A page on another site cannot make the browser sign in, upload,
        # correct or delete with this user's cookie (services/identity.py: check_origin).
        try:
            check_origin(request, settings)
        except PlatformError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"error": {"code": exc.code, "message": exc.message, "simulated": False}},
            )
        response = await call_next(request)
        # API answers carry private data (results, corrections, chat, usage): never cache them, in
        # the browser or a proxy. Routes that set their own policy (the original file, picture crops:
        # also no-store) keep it. Static frontend assets are not served here, so they are unaffected.
        if request.url.path.startswith(API_PREFIX):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    register_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(ocr.router, prefix=API_PREFIX)
    app.include_router(assistant.router, prefix=API_PREFIX)

    log = logging.getLogger(__name__)
    log.info(
        "platform started",
        extra={"ocr_mode": settings.ocr_mode, "live_configured": settings.live_service_configured,
               "storage": "sqlite-documents"},  # no file system paths in logs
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
