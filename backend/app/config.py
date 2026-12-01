"""Platform configuration, loaded from environment variables (and backend/.env if present).

Every setting has a safe default so the app starts with no .env file at all: mock mode
on, no OCR service URL, no API key. These are the *platform's* variables; the OCR
service has its own (OCR_SERVICE_HOST, OCR_PARSE_ENDPOINT_URL, ...) which we never read.
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from urllib.parse import urlparse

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

    max_upload_mb: int = Field(default=100, gt=0)

    # Show low-level OCR options (mode, engine, picture flags) in the UI's "Advanced settings"
    # and accept them in the API. Unset = on in development, off otherwise, so clients never see
    # OCR jargon unless someone opts in. Set true/false to force it either way.
    expert_mode: bool | None = None

    # Kept as a plain string: pydantic-settings would otherwise expect JSON for a list.
    cors_origins: str = "http://localhost:5173"

    @field_validator("ocr_service_url")
    @classmethod
    def _validate_service_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value:
            parsed = urlparse(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("OCR_SERVICE_URL must be an http(s) URL such as http://ocr-host:8088")
        return value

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
