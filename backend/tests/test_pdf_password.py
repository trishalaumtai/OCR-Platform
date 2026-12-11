"""Password-protected PDFs: unlocked on the server with the user's password, only when needed.

The OCR service takes no password, so the platform unlocks the PDF and stores and sends the
unlocked copy. The password itself is never stored or logged.
"""
from __future__ import annotations

import io
import logging

import pytest
from pypdf import PdfReader, PdfWriter

from .conftest import SAMPLE_BYTES, make_pdf

PASSWORD = "S3cret-PDF-password-SENTINEL"


def locked_pdf(pages: int = 2, *, user_password: str = PASSWORD, algorithm: str = "AES-256") -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf(pages))))
    writer.encrypt(user_password=user_password, owner_password="owner-only-pw", algorithm=algorithm)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def upload(client, data: bytes, name="locked.pdf", password: str | None = None, content_type="application/pdf"):
    form = {"pdf_password": password} if password is not None else {}
    return client.post("/api/ocr/process", files={"document": (name, data, content_type)}, data=form)


def error_of(response):
    return response.status_code, response.json()["error"]["code"]


def stored_files(client) -> list:
    root = client.app.state.file_store.root
    return [p for p in root.rglob("*") if p.is_file()]


def test_a_locked_pdf_without_a_password_asks_for_one(client):
    response = upload(client, locked_pdf())
    assert error_of(response) == (422, "pdf_password_required")
    assert stored_files(client) == []  # nothing kept


def test_a_wrong_password_is_refused(client):
    response = upload(client, locked_pdf(), password="not it")
    assert error_of(response) == (422, "pdf_password_incorrect")
    assert stored_files(client) == []


@pytest.mark.parametrize("algorithm", ["AES-256", "AES-128", "RC4-128"])
def test_the_right_password_unlocks_and_processes_it(client, algorithm):
    response = client.process(
        files={"document": ("locked.pdf", locked_pdf(3, algorithm=algorithm), "application/pdf")},
        data={"pdf_password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    job = response.json()
    original = client.get(f"/api/ocr/jobs/{job['job_id']}/file")
    assert original.status_code == 200
    reader = PdfReader(io.BytesIO(original.content))
    assert not reader.is_encrypted and len(reader.pages) == 3  # the unlocked copy is what is kept
    assert PASSWORD.encode() not in original.content


def test_a_pdf_protected_only_against_editing_needs_no_password(client):
    response = client.process(files={"document": ("edit-locked.pdf", locked_pdf(user_password=""), "application/pdf")})
    assert response.status_code == 200, response.text


def test_a_password_sent_with_an_unprotected_file_is_ignored(client):
    plain = client.process(files={"document": ("plain.pdf", make_pdf(1), "application/pdf")}, data={"pdf_password": "x"})
    assert plain.status_code == 200, plain.text
    image = client.process(files={"document": ("photo.png", SAMPLE_BYTES["png"], "image/png")}, data={"pdf_password": "x"})
    assert image.status_code == 200, image.text
    stored = client.get(f"/api/ocr/jobs/{plain.json()['job_id']}/file").content
    assert not PdfReader(io.BytesIO(stored)).is_encrypted and len(PdfReader(io.BytesIO(stored)).pages) == 1


def test_an_overlong_password_is_refused_without_echoing_it(client):
    long_password = PASSWORD * 100
    response = upload(client, locked_pdf(), password=long_password)
    assert response.status_code == 422
    assert PASSWORD not in response.text


def test_the_password_is_never_logged_or_stored(client, caplog):
    caplog.set_level(logging.DEBUG)
    upload(client, locked_pdf(), password="wrong " + PASSWORD)
    done = client.process(
        files={"document": ("locked.pdf", locked_pdf(), "application/pdf")}, data={"pdf_password": PASSWORD}
    )
    assert done.status_code == 200
    logged = " ".join(
        str(value) for record in caplog.records for value in (record.getMessage(), *record.__dict__.values())
    )
    assert PASSWORD not in logged
    job = client.get(f"/api/ocr/jobs/{done.json()['job_id']}").text
    assert PASSWORD not in job
