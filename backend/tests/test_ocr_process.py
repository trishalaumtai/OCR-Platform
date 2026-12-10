import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.platform import MockScenario
from app.services.file_service import sanitize_filename
from app.services.mock_ocr import MOCK_NOTICE

from .conftest import UserClient, SAMPLE_BYTES, make_settings


def post(client, filename, data, content_type="application/octet-stream", **form):
    return client.post("/api/ocr/process", files={"document": (filename, data, content_type)}, data=form)


@pytest.mark.parametrize(
    "filename, fmt",
    [("a.pdf", "pdf"), ("a.PNG", "png"), ("a.jpg", "jpeg"), ("a.jpeg", "jpeg"),
     ("a.bmp", "bmp"), ("a.tif", "tiff"), ("a.tiff", "tiff"), ("a.webp", "webp")],
)
def test_supported_formats_are_accepted(client, filename, fmt):
    response = post(client, filename, SAMPLE_BYTES[fmt])
    assert response.status_code == 200, response.text
    assert response.json()["uploaded_file"]["detected_format"] == fmt


def test_mock_response_is_clearly_simulated(client):
    body = post(client, "my-scan.pdf", SAMPLE_BYTES["pdf"]).json()
    assert body["source"] == "mock" and body["simulated"] is True
    assert body["notice"] == MOCK_NOTICE
    assert body["mock_scenario"] == "standard"
    assert body["uploaded_file"]["filename"] == "my-scan.pdf"
    # The fixture keeps its own name: we never pretend the upload was recognised.
    assert body["result"]["document_name"] != "my-scan.pdf"


def test_default_goal_and_resolved_options(client):
    body = post(client, "a.pdf", SAMPLE_BYTES["pdf"]).json()
    assert body["goal"] == "editable_copy"
    # mode/engine are left to the OCR service (null = not sent).
    assert body["options"] == {"mode": None, "engine": None, "describe_pictures": False, "include_crops": True}
    assert body["expert_overrides_used"] is False


@pytest.mark.parametrize(
    "goal, describe, crops",
    [("editable_copy", False, True), ("text_only", False, False), ("tables", False, False), ("accessible", True, True)],
)
def test_goal_sets_picture_options(client, goal, describe, crops):
    body = post(client, "a.pdf", SAMPLE_BYTES["pdf"], goal=goal).json()
    assert body["goal"] == goal
    assert (body["options"]["describe_pictures"], body["options"]["include_crops"]) == (describe, crops)


def test_unknown_goal_is_rejected(client):
    response = post(client, "a.pdf", SAMPLE_BYTES["pdf"], goal="everything")
    assert response.status_code == 422 and "goal" in response.json()["error"]["message"]


def test_mock_applies_picture_options(client):
    pictures = lambda goal: [  # noqa: E731
        e for p in post(client, "a.png", SAMPLE_BYTES["png"], goal=goal, mock_scenario="pictures").json()["result"]["pages"]
        for e in p["elements"] if e["type"] == "Picture"
    ]
    text_only = pictures("text_only")
    assert all(e["description"] == "" and e["image_url"] is None for e in text_only)
    accessible = pictures("accessible")
    assert any(e["description"] for e in accessible) and all(e["image_url"] for e in accessible)


def test_no_caption_warning_when_pictures_not_described(client):
    body = post(client, "a.png", SAMPLE_BYTES["png"], goal="text_only", mock_scenario="pictures").json()
    assert not any("picture caption" in w for w in body["result"]["warnings"])


@pytest.mark.parametrize(
    "field, value", [("mode", "force_ocr"), ("engine", "nemotron-parse"), ("describe_pictures", "true"), ("include_crops", "false")]
)
def test_expert_options_rejected_when_disabled(field, value):
    with UserClient(create_app(make_settings(expert_mode=False))) as client:
        response = post(client, "a.pdf", SAMPLE_BYTES["pdf"], **{field: value})
    assert response.status_code == 422 and response.json()["error"]["code"] == "expert_options_disabled"


def test_expert_options_override_goal_when_enabled():
    with UserClient(create_app(make_settings(expert_mode=True))) as client:
        body = post(client, "a.pdf", SAMPLE_BYTES["pdf"], goal="text_only", mode="force_ocr",
                    engine="nemoretriever-ocr", describe_pictures="true").json()
        options = client.get("/api/ocr/options").json()
    assert body["options"] == {"mode": "force_ocr", "engine": "nemoretriever-ocr",
                               "describe_pictures": True, "include_crops": False}
    assert body["expert_overrides_used"] is True
    assert options["expert_mode"] is True and options["modes"] == ["auto", "force_ocr", "text_layer"]


def test_mock_scenario_rejected_outside_development():
    # Day 3: rejected (it used to be silently ignored) so a misconfigured client finds out.
    with UserClient(create_app(make_settings(app_env="production"))) as client:
        response = post(client, "a.png", SAMPLE_BYTES["png"], mock_scenario="failure")
        options = client.get("/api/ocr/options").json()
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "mock_scenario_unavailable"
    assert options["mock_scenarios"] == []
    # Without a scenario the same server still processes normally.
    with UserClient(create_app(make_settings(app_env="production"))) as client:
        assert post(client, "a.png", SAMPLE_BYTES["png"]).json()["mock_scenario"] == "standard"


# The failure and long_document (background job) scenarios have their own tests.
@pytest.mark.parametrize(
    "scenario",
    [s for s in MockScenario if s not in (MockScenario.failure, MockScenario.long_document)],
    ids=lambda s: s.value,
)
def test_each_scenario_returns_its_fixture(client, scenario):
    response = post(client, "a.png", SAMPLE_BYTES["png"], mock_scenario=scenario.value)
    assert response.status_code == 200
    assert response.json()["mock_scenario"] == scenario.value


def test_failure_scenario_is_a_simulated_502(client):
    response = post(client, "a.png", SAMPLE_BYTES["png"], mock_scenario="failure")
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "ocr_service_failed" and error["simulated"] is True


@pytest.mark.parametrize("filename", ["notes.docx", "archive.zip", "README", "image.gif"])
def test_unsupported_extension_is_rejected(client, filename):
    response = post(client, filename, b"anything")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_file_type"


def test_renamed_file_is_rejected_by_content_check(client):
    response = post(client, "fake.pdf", b"MZ\x90\x00 this is not a pdf")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "file_content_mismatch"
    response = post(client, "photo.png", SAMPLE_BYTES["jpeg"])
    assert response.json()["error"]["code"] == "file_content_mismatch"


def test_empty_file_is_rejected(client):
    response = post(client, "a.pdf", b"")
    assert response.status_code == 422 and response.json()["error"]["code"] == "empty_file"


def test_missing_file_is_rejected(client):
    response = client.post("/api/ocr/process", data={"mode": "auto"})
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"


def test_invalid_option_is_rejected(client):
    response = post(client, "a.pdf", SAMPLE_BYTES["pdf"], mode="bogus")
    assert response.status_code == 422 and "mode" in response.json()["error"]["message"]


def test_oversized_file_is_rejected():
    with UserClient(create_app(make_settings(max_upload_mb=1))) as client:
        response = post(client, "big.pdf", SAMPLE_BYTES["pdf"] + b"0" * (1024 * 1024))
    assert response.status_code == 413 and response.json()["error"]["code"] == "file_too_large"


def test_filename_path_is_stripped(client):
    body = post(client, "../../etc/evil.pdf", SAMPLE_BYTES["pdf"]).json()
    assert body["uploaded_file"]["filename"] == "evil.pdf"


@pytest.mark.parametrize(
    "raw, expected",
    [("..\\..\\win\\a.pdf", "a.pdf"), ("bad\x07\x00name.png", "badname.png"), ("", "document"),
     (None, "document"), ("  spaced   out .pdf ", "spaced out .pdf"), ("x" * 300 + ".pdf", "x" * 196 + ".pdf")],
)
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_options_endpoint(client):
    body = client.get("/api/ocr/options").json()
    assert body["ocr_mode"] == "mock"
    assert body["supported_extensions"] == ["bmp", "jpeg", "jpg", "pdf", "png", "tif", "tiff", "webp"]
    assert [g["id"] for g in body["goals"]] == ["editable_copy", "text_only", "tables", "accessible"]
    assert body["default_goal"] == "editable_copy"
    # Advanced settings default to on in development (the test settings use APP_ENV=development).
    assert body["expert_mode"] is True and body["modes"] == ["auto", "force_ocr", "text_layer"]
    assert body["engines"] == ["auto", "nemotron-parse", "nemoretriever-ocr"]
    assert len(body["mock_scenarios"]) == len(MockScenario)


def test_live_mode_without_url_gives_configuration_error():
    with UserClient(create_app(make_settings(ocr_mock_mode=False))) as client:
        assert client.get("/api/health").json()["live_service_configured"] is False
        response = post(client, "a.pdf", SAMPLE_BYTES["pdf"])
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "live_service_not_configured"
