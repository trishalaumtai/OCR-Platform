from __future__ import annotations

import io
import itertools
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app



def make_pdf(pages: int = 1) -> bytes:
    """A real (blank) PDF with ``pages`` pages, so the server-side page count can read it."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


# Minimal byte strings that pass the magic-number and structure checks for each format.
SAMPLE_BYTES = {
    "pdf": make_pdf(1),
    "png": b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + b"\x00" * 32,
    "jpeg": b"\xff\xd8\xff\xe0" + b"\x00" * 32,
    "bmp": b"BM" + b"\x00" * 12 + (40).to_bytes(4, "little") + b"\x00" * 32,
    # One image directory at offset 8 (0 entries, no next IFD): a valid one-frame TIFF header.
    "tiff": b"II*\x00\x08\x00\x00\x00" + b"\x00" * 32,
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
    Limits are generous here so unrelated tests never hit them; tests/test_access_control.py sets
    small ones on purpose.
    """
    data_dir = TEST_DATA_DIR / uuid.uuid4().hex
    values = {
        "ocr_mock_mode": True,
        "ocr_mock_delay_seconds": 0,
        "data_dir": data_dir,
        "sweeper_enabled": False,
        "job_poller_enabled": False,
        "ocr_user_rate_limit_per_minute": 10_000,
        "ocr_ip_rate_limit_per_minute": 10_000,
        "login_rate_limit_per_minute": 10_000,
        "assistant_rate_limit_per_minute": 10_000,
        "ocr_daily_page_quota": 1_000_000,
        "ocr_max_active_jobs_per_user": 1_000,
        **overrides,
    }
    return Settings(_env_file=None, **values)


TEST_PASSWORD = "correct horse battery"
_usernames = (f"user{n}" for n in itertools.count(1))


def create_user(app, username: str | None = None, password: str = TEST_PASSWORD) -> str:
    """Provision an account directly in the app's database (as scripts/users.py does)."""
    from app.services.identity import hash_password

    username = username or next(_usernames)
    app.state.accounts.create_user(username, hash_password(password))
    return username


class UserClient(TestClient):
    """A TestClient that is a signed-in user: on entering it creates a new account and signs in.
    Two UserClients on the same app are two different users. Pass ``cookies`` (an existing
    session, e.g. after a simulated restart) to skip the sign-in, or ``username`` to sign in as a
    user that already exists."""

    def __init__(self, app, *, username: str | None = None, password: str = TEST_PASSWORD, **kwargs):
        # https, so the session cookie is sent back even when it is Secure (APP_ENV != development).
        kwargs.setdefault("base_url", "https://testserver")
        super().__init__(app, **kwargs)
        self._sign_in = "cookies" not in kwargs
        self._username = username
        self._password = password

    def __enter__(self):
        super().__enter__()
        if self._sign_in:
            username = self._username or create_user(self.app, password=self._password)
            response = self.post("/api/auth/login", json={"username": username, "password": self._password})
            assert response.status_code == 200, response.text
            self.username = username
        return self


@pytest.fixture
def client() -> TestClient:
    with UserClient(create_app(make_settings())) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def fast_password_hashing(monkeypatch):
    """Argon2 with tiny parameters in tests (the real ones are deliberately slow)."""
    from argon2 import PasswordHasher

    from app.services import identity

    cheap = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    monkeypatch.setattr(identity, "_hasher", cheap)
    monkeypatch.setattr(identity, "_DUMMY_HASH", cheap.hash("not-a-real-password"))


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

