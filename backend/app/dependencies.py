"""FastAPI dependencies. Settings and the OCR client are created once in ``create_app`` and shared."""

from __future__ import annotations

from fastapi import Request

from .config import Settings
from .services.document_processing import JobRegistry
from .services.ocr_client import OcrClient


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_ocr_client(request: Request) -> OcrClient:
    return request.app.state.ocr_client


def get_job_registry(request: Request) -> JobRegistry:
    return request.app.state.job_registry
