"""FastAPI dependencies. Settings, the OCR client, the document store and the file store are
created once in ``create_app`` and shared; the current owner is resolved per request."""

from __future__ import annotations

from fastapi import Request, Response

from .config import Settings
from .services.identity import resolve_owner
from .services.ocr_client import OcrClient
from .storage.documents import DocumentStore
from .storage.files import FileStore


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_ocr_client(request: Request) -> OcrClient:
    return request.app.state.ocr_client


def get_store(request: Request) -> DocumentStore:
    return request.app.state.store


def get_file_store(request: Request) -> FileStore:
    return request.app.state.file_store


def get_owner(request: Request, response: Response) -> str:
    """The owner id this request acts as (an anonymous session cookie, issued if missing)."""
    return resolve_owner(request, response, request.app.state.settings)
