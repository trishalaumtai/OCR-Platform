"""Upload validation: formats, MIME types, size, empty, mismatched and damaged files, options."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.file_service import CANONICAL_MEDIA_TYPES, structure_problem

from .conftest import UserClient, SAMPLE_BYTES, make_settings


def post(client, filename, data, content_type="application/octet-stream", **form):
    return client.post("/api/ocr/process", files={"document": (filename, data, content_type)}, data=form)


def error_of(response):
    return response.status_code, response.json()["error"]["code"]


# ── MIME types ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "filename, fmt, content_type",
    [
        ("a.pdf", "pdf", "application/pdf"),
        ("a.jpg", "jpeg", "image/jpeg"),
        ("a.png", "png", "image/png"),
        ("a.bmp", "bmp", "image/x-ms-bmp"),
        ("a.tif", "tiff", "image/tiff"),
        ("a.webp", "webp", "image/webp"),
        # Browsers often send a generic type (or none) for BMP, TIFF and WebP.
        ("a.tiff", "tiff", "application/octet-stream"),
        ("a.webp", "webp", ""),
        ("a.pdf", "pdf", "application/pdf; charset=binary"),
    ],
)
def test_matching_or_generic_media_type_is_accepted(client, filename, fmt, content_type):
    response = post(client, filename, SAMPLE_BYTES[fmt], content_type)
    assert response.status_code == 200, response.text
    assert response.json()["uploaded_file"]["detected_format"] == fmt


@pytest.mark.parametrize(
    "filename, fmt, content_type", [("a.pdf", "pdf", "text/html"), ("a.png", "png", "image/jpeg")]
)
def test_contradicting_media_type_is_rejected(client, filename, fmt, content_type):
    response = post(client, filename, SAMPLE_BYTES[fmt], content_type)
    assert error_of(response) == (422, "media_type_mismatch")
    assert "not supported" in response.json()["error"]["message"]


def test_canonical_media_type_covers_every_format():
    assert set(CANONICAL_MEDIA_TYPES) == {"pdf", "jpeg", "png", "bmp", "tiff", "webp"}


# ── Damaged or fake content ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "filename, data",
    [
        ("notes.bmp", b"BMW service report\nThis is a text file that starts with BM."),
        ("cut.png", b"\x89PNG\r\n\x1a\n\x00\x00"),
        ("bare.pdf", b"%PDF-1.7\n"),
        ("odd.webp", b"RIFF\x24\x00\x00\x00WEBPJUNK" + b"\x00" * 16),
        ("tiny.tif", b"II*\x00"),
    ],
)
def test_damaged_files_are_rejected(client, filename, data):
    response = post(client, filename, data)
    assert error_of(response) == (422, "file_damaged")
    assert response.json()["error"]["message"].startswith("The document could not be opened")


@pytest.mark.parametrize("fmt", list(SAMPLE_BYTES))
def test_sample_files_pass_structure_checks(fmt):
    data = SAMPLE_BYTES[fmt]
    assert structure_problem(fmt, data, len(data), has_objects=b"obj" in data) is None


def test_mismatched_content_message_is_readable(client):
    response = post(client, "photo.png", SAMPLE_BYTES["jpeg"])
    assert error_of(response) == (422, "file_content_mismatch")
    assert "looks like a JPEG file" in response.json()["error"]["message"]


# ── Size limit and empty files ───────────────────────────────────────────────


def test_file_at_the_limit_is_accepted():
    limit = 1024 * 1024
    data = SAMPLE_BYTES["pdf"] + b"0" * (limit - len(SAMPLE_BYTES["pdf"]))
    with UserClient(create_app(make_settings(max_upload_mb=1))) as client:
        assert post(client, "exact.pdf", data).status_code == 200


def test_oversized_message_names_the_limit():
    with UserClient(create_app(make_settings(max_upload_mb=1))) as client:
        response = post(client, "big.pdf", SAMPLE_BYTES["pdf"] + b"0" * (1024 * 1024))
    assert error_of(response) == (413, "file_too_large")
    assert response.json()["error"]["message"] == "The selected file exceeds the maximum allowed size of 1 MB."


def test_empty_file_message(client):
    response = post(client, "a.png", b"")
    assert response.json()["error"]["message"] == "The selected file is empty."


def test_unsupported_message_lists_accepted_formats(client):
    message = post(client, "notes.docx", b"PK\x03\x04").json()["error"]["message"]
    assert message.startswith("This file format ('.docx') is not supported")
    assert ".pdf" in message and ".webp" in message


# ── Processing options ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "field, value", [("mode", "fast"), ("engine", "tesseract"), ("describe_pictures", "maybe"), ("goal", "all")]
)
def test_invalid_option_values_are_rejected(client, field, value):
    response = post(client, "a.pdf", SAMPLE_BYTES["pdf"], **{field: value})
    assert error_of(response) == (422, "invalid_request")


def test_expert_options_default_off_outside_development():
    with UserClient(create_app(make_settings(app_env="production"))) as client:
        options = client.get("/api/ocr/options").json()
        response = post(client, "a.pdf", SAMPLE_BYTES["pdf"], mode="force_ocr")
    assert options["expert_mode"] is False and options["modes"] == []
    assert error_of(response) == (422, "expert_options_disabled")


def test_expert_mode_can_be_forced_on_in_production():
    with UserClient(create_app(make_settings(app_env="production", expert_mode=True))) as client:
        body = post(client, "a.pdf", SAMPLE_BYTES["pdf"], engine="nemoretriever-ocr").json()
    assert body["options"]["engine"] == "nemoretriever-ocr" and body["expert_overrides_used"] is True


def test_options_report_goal_picture_defaults(client):
    goals = {g["id"]: g for g in client.get("/api/ocr/options").json()["goals"]}
    assert (goals["accessible"]["describe_pictures"], goals["accessible"]["include_crops"]) == (True, True)
    assert (goals["text_only"]["describe_pictures"], goals["text_only"]["include_crops"]) == (False, False)


def test_options_reach_the_ocr_client_unchanged():
    """The selected options are what the OCR client receives, not just what the response echoes."""
    from app.services.ocr_client import OcrRun
    from app.services.mock_ocr import load_result_fixture
    from app.schemas.platform import MockScenario

    seen = {}

    class RecordingClient:
        source = "mock"

        async def process(self, document, options, mock_scenario=None):
            seen.update(options=options, scenario=mock_scenario, media_type=document.media_type)
            return OcrRun(result=load_result_fixture(MockScenario.standard), source="mock", simulated=True)

    with UserClient(create_app(make_settings(), ocr_client=RecordingClient())) as client:
        post(client, "a.tif", SAMPLE_BYTES["tiff"], goal="accessible", mode="text_layer", include_crops="false",
             mock_scenario="table")
    options = seen["options"]
    assert (options.mode.value, options.engine, options.describe_pictures, options.include_crops) == (
        "text_layer", None, True, False)
    assert seen["scenario"].value == "table" and seen["media_type"] == "image/tiff"


# ── Unexpected errors never leak details ─────────────────────────────────────


def test_unexpected_error_returns_generic_message():
    class BrokenClient:
        source = "mock"

        async def process(self, *args, **kwargs):
            raise RuntimeError("secret internal detail")

    app = create_app(make_settings(), ocr_client=BrokenClient())
    with UserClient(app, raise_server_exceptions=False) as client:
        response = post(client, "a.pdf", SAMPLE_BYTES["pdf"])
    assert error_of(response) == (500, "internal_error")
    assert "secret" not in response.text
