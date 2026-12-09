from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

# Minimal byte strings that pass the magic-number and structure checks for each format.
SAMPLE_BYTES = {
    "pdf": b"%PDF-1.7\n1 0 obj\n<< >>\nendobj\n%%EOF\n",
    "png": b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + b"\x00" * 32,
    "jpeg": b"\xff\xd8\xff\xe0" + b"\x00" * 32,
    "bmp": b"BM" + b"\x00" * 12 + (40).to_bytes(4, "little") + b"\x00" * 32,
    "tiff": b"II*\x00" + b"\x00" * 32,
    "webp": b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32,
}

# Every test app gets its own throwaway folder in here (SQLite document store + stored files),
# so tests stay isolated and never touch the real backend/data.
TEST_DATA_DIR = Path(tempfile.gettempdir()) / "ocr-platform-test-data"


def pytest_sessionfinish(session, exitstatus):  # noqa: ANN001
    shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)


def make_settings(**overrides) -> Settings:
    """Settings that ignore any real backend/.env file, so tests are reproducible.

    Each call gets a fresh data folder (database and files); pass ``data_dir`` to override.
    Background tasks are off: the tests that need a poll or a sweep run it explicitly.
    """
    data_dir = TEST_DATA_DIR / uuid.uuid4().hex
    values = {
        "ocr_mock_mode": True,
        "ocr_mock_delay_seconds": 0,
        "data_dir": data_dir,
        "sweeper_enabled": False,
        "job_poller_enabled": False,
        **overrides,
    }
    return Settings(_env_file=None, **values)


@pytest.fixture
def client() -> TestClient:
    with TestClient(create_app(make_settings())) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def forbid_real_network(monkeypatch):
    """Fail any test that tries to open a real HTTP connection through httpx.

    TestClient uses its own in-process transport, and the live-client tests use
    httpx.MockTransport, so neither is affected.
    """

    async def refuse(*args, **kwargs):
        raise AssertionError("tests must not make real network requests")

    import httpx

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)

