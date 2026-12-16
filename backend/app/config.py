"""Platform configuration, loaded from environment variables (and backend/.env if present).

Every setting has a default so the app starts with no .env file at all, but without
OCR_SERVICE_URL every document fails with 503 live_service_not_configured (results only ever come
from the real OCR service). Unknown keys in .env (e.g. settings removed in an older version) are
ignored. These are the *platform's* variables; the OCR service has its own
(OCR_SERVICE_HOST, OCR_PARSE_ENDPOINT_URL, ...) which we never read.
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from urllib.parse import urlparse

from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve backend/.env relative to this file so it is found no matter which
# directory uvicorn is started from.
BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,  # Settings(max_upload_mb=...) in tests, MAX_FILE_SIZE_MB in .env
    )

    app_name: str = "OCR Platform"
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000

    # Base URL of the OCR service (required for processing documents).
    ocr_service_url: str = ""
    # SecretStr hides the value in repr()/logs; call .get_secret_value() to read it.
    ocr_service_api_key: SecretStr = SecretStr("")
    ocr_request_timeout: float = Field(default=120, gt=0)

    # ── Upload limits (docs/ARCHITECTURE.md §5.13). ILLUSTRATIVE prototype defaults: larger values
    # only change these numbers, but must fit the hardware, storage, the OCR service and the quotas.
    max_upload_mb: int = Field(default=50, gt=0, validation_alias=AliasChoices("MAX_FILE_SIZE_MB", "MAX_UPLOAD_MB"))
    max_pages_per_document: int = Field(default=50, ge=1)
    # Images larger than this (width x height, in millions of pixels) are refused before OCR:
    # protects against "decompression bombs". 90 MP is Pillow's own warning threshold.
    max_image_megapixels: float = Field(default=90, gt=0)
    max_files_per_batch: int = Field(default=10, ge=1)
    max_batch_size_mb: int = Field(default=500, ge=1)
    max_batch_pages: int = Field(default=500, ge=1)
    # Uploads one user may send at the same time (the browser sends a batch this many at a time).
    max_concurrent_uploads: int = Field(default=2, ge=1)
    # Documents one user may have waiting or running at once (bounds the queue).
    max_queued_jobs_per_user: int = Field(default=20, ge=1)
    # How often a failed document may be tried in total (the first try plus retries).
    max_job_attempts: int = Field(default=3, ge=1)
    # Refuse to start a second backend process on the same DATA_DIR or database (one dispatcher).
    process_lock_enabled: bool = True

    # ── Storage (see docs/DATABASE.md). Each job is one nested JSON document (JSONB) in PostgreSQL;
    # accounts and accounting are ordinary tables there too. Uploaded files stay on disk in DATA_DIR.
    data_dir: Path = BACKEND_DIR / "data"
    # postgresql://USER:PASSWORD@HOST:5432/DATABASE. Required. Backend only: never sent to the browser.
    database_url: str = Field(default="", repr=False)
    # The PostgreSQL schema to use (tests use a throwaway schema each). Lower-case letters, digits, _.
    database_schema: str = Field(default="public", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    # Connections kept open by the backend (the stores' worker threads share them).
    database_pool_size: int = Field(default=10, ge=1, le=100)
    # Every job, its result and its stored file are deleted this many hours after the upload.
    retention_hours: int = Field(default=24, ge=1)
    # Seconds between clean-up runs (deletes expired jobs and their files).
    sweeper_interval_seconds: float = Field(default=300, gt=0)
    sweeper_enabled: bool = True
    # Seconds between checks of jobs the OCR service is still working on. Finished results are
    # stored by this background check, so they are kept even if the browser was closed.
    job_poll_interval_seconds: float = Field(default=15, gt=0)
    job_poller_enabled: bool = True
    # The dispatcher starts queued documents (services/dispatcher.py). It is woken whenever a job is
    # queued or ends, and also looks for work on its own this often.
    dispatcher_enabled: bool = True
    dispatch_interval_seconds: float = Field(default=2, gt=0)
    # At a normal shutdown, documents being sent get this long to finish before they are cut off
    # (a cut-off document is failed at the next start and its slot kept until the request limit).
    dispatcher_shutdown_grace_seconds: float = Field(default=10, ge=0)
    # How long the OCR service keeps a job (its OCR_JOB_TTL_SECONDS). A job still "processing"
    # after this can never finish and is marked failed.
    ocr_service_job_ttl_seconds: float = Field(default=3600, gt=0)

    # ── Sign-in, rate limits and quotas (see docs/ACCESS_CONTROL.md). Users are created by an
    # administrator (python -m scripts.users); there is no public sign-up. The numeric defaults are
    # ILLUSTRATIVE prototype values: production values still need the supervisor's approval.
    auth_session_hours: float = Field(default=12, gt=0)
    login_rate_limit_per_minute: int = Field(default=5, ge=1)  # per client IP, and per username
    ocr_user_rate_limit_per_minute: int = Field(default=10, ge=1)
    ocr_ip_rate_limit_per_minute: int = Field(default=30, ge=1)
    ocr_daily_page_quota: int = Field(default=100, ge=1)  # pages per user per UTC day
    # Documents processed at the same time (sent to the OCR service); more wait in the queue.
    ocr_max_active_jobs_per_user: int = Field(
        default=2, ge=1, validation_alias=AliasChoices("MAX_CONCURRENT_JOBS_PER_USER", "OCR_MAX_ACTIVE_JOBS_PER_USER")
    )
    ocr_max_active_jobs_global: int | None = Field(default=4, ge=1)  # blank = no global cap
    assistant_rate_limit_per_minute: int = Field(default=20, ge=1)  # per user; not part of the page quota
    # Reverse proxies whose X-Forwarded-For is believed (IPs or CIDR ranges, comma-separated).
    # Blank = the direct peer address is the client's address and forwarding headers are ignored.
    trusted_proxy_ips: str = ""

    # ── Exports (docs: services/exports/, routes/exports.py). Every download is generated on the
    # server; CPU work runs in worker threads, never on the event loop.
    # Documents in one background ZIP export.
    export_max_documents: int = Field(default=100, ge=1)
    # Background ZIP exports built at the same time (for everyone); the rest wait in the queue.
    export_concurrency: int = Field(default=1, ge=1)
    # ZIP exports one user may have waiting or being built at once.
    export_max_active_per_user: int = Field(default=2, ge=1)
    # Single-document downloads per user per minute.
    export_rate_limit_per_minute: int = Field(default=30, ge=1)
    # Single-document downloads generated at the same time (for everyone); others wait their turn.
    export_single_concurrency: int = Field(default=2, ge=1)
    export_worker_enabled: bool = True

    # Show low-level OCR options (mode, engine, picture flags) in the UI's "Advanced settings"
    # and accept them in the API. Unset = on in development, off otherwise, so clients never see
    # OCR jargon unless someone opts in. Set true/false to force it either way.
    expert_mode: bool | None = None

    # Kept as a plain string: pydantic-settings would otherwise expect JSON for a list.
    cors_origins: str = "http://localhost:5173"

    # Preview/review deployments only: a host-side proxy may rewrite the Host header, so the
    # browser's Origin cannot be matched. Turning this on disables the cross-site (CSRF) origin
    # check — never enable it on a real deployment.
    allow_any_origin: bool = False

    # ── AI assistant (LLM). Independent of the OCR settings above.
    # LLM_ENABLED=false hides the assistant. LLM_ENABLED=true calls the model server (Ollama) at
    # LLM_BASE_URL; if it fails the user gets an error, never made-up text.
    llm_enabled: bool = False
    llm_provider: Literal["ollama"] = "ollama"
    llm_base_url: str = "http://localhost:11434"
    llm_model: str = ""
    # Only for a model server behind an authenticating proxy; plain local Ollama needs none.
    llm_api_key: SecretStr = SecretStr("")
    llm_timeout_seconds: float = Field(default=60, gt=0)
    llm_max_context_chars: int = Field(default=12000, ge=500)
    llm_max_history_messages: int = Field(default=12, ge=0)
    llm_max_message_chars: int = Field(default=2000, ge=50)
    # AI document tools (routes/ai_tools.py, services/ai_tools/): background tasks over a document's text.
    ai_max_active_per_user: int = Field(default=2, ge=1)  # queued or running tasks per user
    ai_max_document_chars: int = Field(default=400_000, ge=1000)  # summary/translation/review refuse longer
    ai_chunk_chars: int = Field(default=12_000, ge=1000)  # document text per model request
    ai_concurrency: int = Field(default=1, ge=1)  # tasks run at once, for everyone
    ai_worker_enabled: bool = True

    @field_validator("ocr_service_url")
    @classmethod
    def _validate_service_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value:
            parsed = urlparse(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("OCR_SERVICE_URL must be an http(s) URL such as http://ocr-host:8088")
        return value

    @field_validator("llm_base_url")
    @classmethod
    def _validate_llm_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value:
            parsed = urlparse(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("LLM_BASE_URL must be an http(s) URL such as http://localhost:11434")
        return value

    @field_validator("ocr_max_active_jobs_global", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("llm_model")
    @classmethod
    def _strip_model(cls, value: str) -> str:
        return value.strip()

    @property
    def llm_mode(self) -> Literal["disabled", "live"]:
        return "live" if self.llm_enabled else "disabled"

    @cached_property
    def trusted_proxy_networks(self) -> list:
        import ipaddress

        return [ipaddress.ip_network(part.strip(), strict=False) for part in self.trusted_proxy_ips.split(",") if part.strip()]

    @cached_property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def live_service_configured(self) -> bool:
        """True when a live OCR service URL is set. The API key is optional: the service allows open access."""
        return bool(self.ocr_service_url)

    @property
    def api_key_configured(self) -> bool:
        return bool(self.ocr_service_api_key.get_secret_value().strip())

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_batch_bytes(self) -> int:
        return self.max_batch_size_mb * 1024 * 1024

    @property
    def is_development(self) -> bool:
        return self.app_env.strip().lower() == "development"

    @property
    def expert_options_enabled(self) -> bool:
        return self.is_development if self.expert_mode is None else self.expert_mode
