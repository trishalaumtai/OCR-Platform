"""FastAPI application factory.

Run in development (from the backend/ directory):

    .venv/bin/uvicorn app.main:app --reload --port 8000

Swagger UI: http://localhost:8000/docs

Run uvicorn with ``--no-proxy-headers``: the app decides itself which forwarding headers to trust
(TRUSTED_PROXY_IPS, services/identity.py), so a client cannot fake its address for rate limits.

Run exactly one process (no ``--workers``): the job queue, its dispatcher and the processing slots
assume it, and a lock (a file in DATA_DIR plus a PostgreSQL advisory lock) refuses a second process
(services/dispatcher.py).

Startup (see docs/DATABASE.md) prepares DATA_DIR and the PostgreSQL tables, then runs three
background tasks: the dispatcher (starts queued documents within the concurrency limits), the job
poller (stores results of long documents, also after a restart, and frees processing slots), the
export worker (builds ZIP exports of several documents, services/export_worker.py) and the
retention sweeper (deletes every job, export and file after RETENTION_HOURS).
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
from .logging_setup import configure_logging
from .routes import ai_tools, assistant, auth, exports, fields, health, ocr
from .services.identity import check_origin
from .services.limits import UploadGate
from .services.llm import build_llm_client
from .services.llm.base import LlmClient
from .services.dispatcher import Dispatcher, ProcessLock
from .services.ai_tools import AiWorker
from .services.export_worker import ExportWorker
from .services.ocr_client import OcrClient, build_ocr_client
from .services.job_poller import run_job_poller
from .services.retention import RetentionSweeper
from .storage.accounts import AccountStore
from .storage.ai_tasks import AiTaskStore
from .storage.connections import Database
from .storage.documents import DocumentStore
from .storage.export_files import ExportFiles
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
    configure_logging()

    file_store = FileStore(settings.data_dir)
    file_store.prepare()
    export_files = ExportFiles(settings.data_dir)
    export_files.prepare()
    # One PostgreSQL pool for both stores: a reservation stores the job in the same transaction.
    database = Database(settings.database_url, schema=settings.database_schema, pool_size=settings.database_pool_size)
    store = DocumentStore(database, retention_seconds=settings.retention_hours * 3600)
    store.prepare()
    accounts = AccountStore(database)
    accounts.prepare()
    ai_tasks = AiTaskStore(database)
    ai_tasks.prepare()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        lock = ProcessLock(settings.data_dir, database) if settings.process_lock_enabled else None
        if lock:
            lock.acquire()  # a second process on the same DATA_DIR or database stops here
        # A restart ends every OCR request of the previous run that was still being sent: fail those
        # now (the user can retry; they are never re-sent blindly). Queued jobs simply start again.
        interrupted = await app.state.store.fail_interrupted()
        if interrupted:
            logging.getLogger(__name__).info("interrupted jobs failed at startup", extra={"count": interrupted})
        # ZIP exports the previous run was building start again from the beginning.
        await app.state.export_worker.recover()
        # AI tool tasks the previous run was working on go back to the queue.
        await app.state.ai_worker.recover()
        tasks = []
        dispatching = app.state.dispatcher.running() if settings.dispatcher_enabled else None
        if dispatching:
            await dispatching.__aenter__()
        exporting = app.state.export_worker.running() if settings.export_worker_enabled else None
        if exporting:
            await exporting.__aenter__()
        ai_running = app.state.ai_worker.running() if settings.ai_worker_enabled else None
        if ai_running:
            await ai_running.__aenter__()
        if settings.job_poller_enabled:
            tasks.append(
                asyncio.create_task(
                    run_job_poller(
                        app.state.ocr_client, app.state.store, settings, app.state.accounts,
                        on_slots_freed=app.state.dispatcher.notify,
                    )
                )
            )
        if settings.sweeper_enabled:
            sweeper = RetentionSweeper(
                app.state.store, app.state.file_store, settings, app.state.accounts, app.state.export_files,
                ai_tasks=app.state.ai_tasks,
            )
            tasks.append(asyncio.create_task(sweeper.run_forever()))
        try:
            yield
        finally:
            if ai_running:
                await ai_running.__aexit__(None, None, None)
            if exporting:
                await exporting.__aexit__(None, None, None)
            if dispatching:
                await dispatching.__aexit__(None, None, None)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if lock:
                lock.release()
            database.close()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=__version__,
        description="Platform backend for the OCR web prototype.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.file_store = file_store
    app.state.export_files = export_files
    app.state.database = database
    app.state.store = store
    app.state.accounts = accounts
    app.state.ocr_client = ocr_client or build_ocr_client(settings)
    app.state.llm_client = build_llm_client(settings) if llm_client is _UNSET else llm_client
    app.state.dispatcher = Dispatcher(app.state.ocr_client, store, accounts, file_store, settings)
    app.state.export_worker = ExportWorker(app.state.ocr_client, store, file_store, export_files, settings)
    app.state.ai_tasks = ai_tasks
    app.state.ai_worker = AiWorker(ai_tasks, store, lambda: app.state.llm_client, settings)

    # Innermost: simultaneous uploads per user and the declared size, before the body is read.
    app.add_middleware(UploadGate, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        # Credentials: the browser sends its anonymous session cookie (services/identity.py).
        # Safe because allow_origins is an explicit list, never "*".
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
        # Readable by the page on another origin: export file names (Content-Disposition) and
        # how long to wait after a 429 (Retry-After).
        expose_headers=["Content-Disposition", "Retry-After"],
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
                content={"error": {"code": exc.code, "message": exc.message}},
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
    app.include_router(exports.router, prefix=API_PREFIX)
    app.include_router(fields.router, prefix=API_PREFIX)
    app.include_router(assistant.router, prefix=API_PREFIX)
    app.include_router(ai_tools.router, prefix=API_PREFIX)

    log = logging.getLogger(__name__)
    log.info(
        "platform started",
        extra={"live_configured": settings.live_service_configured,
               "storage": "postgresql-jsonb"},  # no file system paths in logs
    )
    if not settings.live_service_configured:
        # Start anyway (health and options still work), but make the misconfiguration obvious.
        # Every processed document will fail with 503 live_service_not_configured.
        log.warning(
            "OCR_SERVICE_URL is not set: document processing will fail until OCR_SERVICE_URL is configured"
        )
    if settings.llm_mode == "live" and not settings.llm_model:
        log.warning("LLM_ENABLED=true but LLM_MODEL is not set: the AI assistant will report unavailable")
    log.info("assistant configured", extra={"llm_mode": settings.llm_mode, "llm_model": settings.llm_model or None})
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    s = Settings()
    uvicorn.run("app.main:app", host=s.app_host, port=s.app_port, reload=s.app_env == "development")
