"""FastAPI dependencies. Settings, the OCR client and the stores are created once in ``create_app``
and shared; the signed-in user is resolved per request from the session cookie."""

from __future__ import annotations

from fastapi import Depends, Request

from .config import Settings
from .services.identity import current_user, owner_of
from .services.ocr_client import OcrClient
from .storage.accounts import AccountStore
from .storage.ai_tasks import AiTaskStore
from .storage.documents import DocumentStore
from .storage.export_files import ExportFiles
from .storage.files import FileStore


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_ocr_client(request: Request) -> OcrClient:
    return request.app.state.ocr_client


def get_store(request: Request) -> DocumentStore:
    return request.app.state.store


def get_file_store(request: Request) -> FileStore:
    return request.app.state.file_store


def get_export_files(request: Request) -> ExportFiles:
    return request.app.state.export_files


def get_accounts(request: Request) -> AccountStore:
    return request.app.state.accounts


def get_ai_tasks(request: Request) -> AiTaskStore:
    return request.app.state.ai_tasks


async def get_user(request: Request) -> dict:
    """The signed-in, active user: 401 ``auth_required`` or 403 ``account_disabled`` otherwise."""
    return await current_user(request, request.app.state.accounts)


async def get_owner(user: dict = Depends(get_user)) -> str:
    """The owner id of everything this request may see, derived from the session on the server."""
    return owner_of(user)
