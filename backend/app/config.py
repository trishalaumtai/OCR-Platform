"""Platform configuration, loaded from environment variables (and backend/.env if present).

Every setting has a safe default so the app starts with no .env file at all: mock mode
on, no OCR service URL, no API key. These are the *platform's* variables; the OCR
service has its own (OCR_SERVICE_HOST, OCR_PARSE_ENDPOINT_URL, ...) which we never read.
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from urllib.parse import urlparse

from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve backend/.env relative to this file so it is found no matter which
# directory uvicorn is started from.
BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "OCR Platform"
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000

    ocr_mock_mode: bool = True
    ocr_service_url: str = ""
    # SecretStr hides the value in repr()/logs; call .get_secret_value() to read it.
    ocr_service_api_key: SecretStr = SecretStr("")
    ocr_request_timeout: float = Field(default=120, gt=0)
    ocr_mock_delay_seconds: float = Field(default=0.8, ge=0)
    # Mock "long document" scenario: total seconds from queued to done (the first quarter is "queued").
    ocr_mock_job_seconds: float = Field(default=4, ge=0)

    max_upload_mb: int = Field(default=100, gt=0)

    # ── Storage (see docs/DATABASE.md). Each job is one JSON document in a SQLite file, and the
    # uploaded file sits next to it on disk; both live under DATA_DIR.
    data_dir: Path = BACKEND_DIR / "data"
    # Optional: put the SQLite file somewhere else (default: DATA_DIR/platform.db).
    database_path: Path | None = None
    # Every job, its result and its stored file are deleted this many hours after the upload.
    retention_hours: int = Field(default=24, ge=1)
    # Seconds between clean-up runs (deletes expired jobs and their files).
    sweeper_interval_seconds: float = Field(default=300, gt=0)
    sweeper_enabled: bool = True
    # Seconds between checks of jobs the OCR service is still working on. Finished results are
    # stored by this background check, so they are kept even if the browser was closed.
    job_poll_interval_seconds: float = Field(default=15, gt=0)
    job_poller_enabled: bool = True
    # How long the OCR service keeps a job (its OCR_JOB_TTL_SECONDS). A job still "processing"
    # after this can never finish and is marked failed.
    ocr_service_job_ttl_seconds: float = Field(default=3600, gt=0)
    # Days a browser keeps its anonymous session cookie (its documents still expire after
    # RETENTION_HOURS). Replaced by real sign-in later.

    # ── Sign-in, rate limits and quotas (see docs/ACCESS_CONTROL.md). Users are created by an
    # administrator (python -m scripts.users); there is no public sign-up. The numeric defaults are
    # ILLUSTRATIVE prototype values: production values still need the supervisor's approval.
    auth_session_hours: float = Field(default=12, gt=0)
    login_rate_limit_per_minute: int = Field(default=5, ge=1)  # per client IP, and per username
    ocr_user_rate_limit_per_minute: int = Field(default=10, ge=1)
    ocr_ip_rate_limit_per_minute: int = Field(default=30, ge=1)
    ocr_daily_page_quota: int = Field(default=100, ge=1)  # pages per user per UTC day
    ocr_max_active_jobs_per_user: int = Field(default=2, ge=1)
    ocr_max_active_jobs_global: int | None = Field(default=None, ge=1)  # blank = no global cap
    assistant_rate_limit_per_minute: int = Field(default=20, ge=1)  # per user; not part of the page quota
    # Reverse proxies whose X-Forwarded-For is believed (IPs or CIDR ranges, comma-separated).
    # Blank = the direct peer address is the client's address and forwarding headers are ignored.
    trusted_proxy_ips: str = ""

    # Show low-level OCR options (mode, engine, picture flags) in the UI's "Advanced settings"
    # and accept them in the API. Unset = on in development, off otherwise, so clients never see
    # OCR jargon unless someone opts in. Set true/false to force it either way.
    expert_mode: bool | None = None

    # Kept as a plain string: pydantic-settings would otherwise expect JSON for a list.
    cors_origins: str = "http://localhost:5173"

    # ── AI assistant (LLM). Independent of the OCR settings above: OCR_MOCK_MODE does not affect it.
    # LLM_ENABLED=false hides the assistant. LLM_MOCK_MODE=true answers with canned text (no network).
    # LLM_MOCK_MODE=false calls the model server; if it fails the user gets an error, never mock text.
    llm_enabled: bool = False
    llm_mock_mode: bool = True
    llm_provider: Literal["ollama"] = "ollama"
    llm_base_url: str = "http://localhost:11434"
    llm_model: str = ""
    # Only for a model server behind an authenticating proxy; plain local Ollama needs none.
    llm_api_key: SecretStr = SecretStr("")
    llm_timeout_seconds: float = Field(default=60, gt=0)
    llm_max_context_chars: int = Field(default=12000, ge=500)
    llm_max_history_messages: int = Field(default=12, ge=0)
    llm_max_message_chars: int = Field(default=2000, ge=50)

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
    def llm_mode(self) -> Literal["disabled", "mock", "live"]:
        if not self.llm_enabled:
            return "disabled"
        return "mock" if self.llm_mock_mode else "live"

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
    def resolved_database_path(self) -> Path:
        """DATABASE_PATH when set, else DATA_DIR/platform.db."""
        return self.database_path or self.data_dir / "platform.db"

    @property
    def is_development(self) -> bool:
        return self.app_env.strip().lower() == "development"

    @property
    def expert_options_enabled(self) -> bool:
        return self.is_development if self.expert_mode is None else self.expert_mode

    @property
    def mock_scenarios_enabled(self) -> bool:
        """The mock-scenario picker is a developer tool: mock mode and APP_ENV=development only."""
        return self.ocr_mock_mode and self.is_development

    @property
    def ocr_mode(self) -> str:
        return "mock" if self.ocr_mock_mode else "live"
