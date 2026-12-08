"""FastAPI dependencies. Settings, the OCR client, the repository and the file store are
created once in ``create_app`` and shared; the current user is resolved per request."""

from __future__ import annotations

from fastapi import Depends, Request

from .config import Settings
from .db.repository import StoredUser, UserRepository
from .services.identity import resolve_user_sub
from .services.ocr_client import OcrClient
from .storage.files import FileStore


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_ocr_client(request: Request) -> OcrClient:
    return request.app.state.ocr_client


def get_repository(request: Request) -> UserRepository:
    return request.app.state.repository


def get_file_store(request: Request) -> FileStore:
    return request.app.state.file_store


async def get_current_user(
    request: Request,
    repository: UserRepository = Depends(get_repository),
) -> StoredUser:
    """The user this request acts as, created in the users table on first use."""
    return await repository.ensure_user(resolve_user_sub(request))
