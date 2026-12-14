import pytest

from app.main import create_app
from app.services.file_service import sanitize_filename

from .conftest import UserClient, SAMPLE_BYTES, make_settings, follow
from .fakes.ocr_service import SUCCESS_SCENARIOS, load_fixture_json


def post(client, filename, data, content_type="application/octet-stream", **form):
    return follow(client, client.post("/api/ocr/process", files={"document": (filename, data, content_type)}, data=form))


@pytest.mark.parametrize(
    "filename, fmt",
    [("a.pdf", "pdf"), ("a.PNG", "png"), ("a.jpg", "jpeg"), ("a.jpeg", "jpeg"),
     ("a.bmp", "bmp"), ("a.tif", "tiff"), ("a.tiff", "tiff"), ("a.webp", "webp")],
)
def test_supported_formats_are_accepted(client, filename, fmt):
    response = post(client, filename, SAMPLE_BYTES[fmt])
    assert response.status_code == 200, response.text
    assert response.json()["uploaded_file"]["detected_format"] == fmt


def test_response_is_the_ocr_service_result(client, fake_ocr):
    body = post(client, "my-scan.pdf", SAMPLE_BYTES["pdf"]).json()
    # No "where did this come from" envelope any more: every result is from the OCR service.
    assert not {"source", "simulated", "notice", "mock_scenario"} & set(body)
    assert body["uploaded_file"]["filename"] == "my-scan.pdf"
    [sent] = fake_ocr.received
    assert (sent.filename, sent.content_type, sent.size_bytes) == ("my-scan.pdf", "application/pdf", len(SAMPLE_BYTES["pdf"]))
    assert body["result"] == fake_ocr.expected_result(sent.job_id)
    assert body["result"]["document_name"] == "my-scan.pdf"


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


def test_picture_options_reach_the_service(client, fake_ocr):
    pictures = lambda goal: [  # noqa: E731
        e for p in post(client, "a-pictures.png", SAMPLE_BYTES["png"], goal=goal).json()["result"]["pages"]
        for e in p["elements"] if e["type"] == "Picture"
    ]
    text_only = pictures("text_only")
    assert all(e["description"] == "" and e["image_url"] is None for e in text_only)
    accessible = pictures("accessible")
    assert any(e["description"] for e in accessible) and all(e["image_url"] for e in accessible)
    assert [(r.params["describe_pictures"], r.params["include_crops"]) for r in fake_ocr.received] == [
        ("false", "false"), ("true", "true")
    ]


def test_no_caption_warning_when_pictures_not_described(client):
    body = post(client, "pictures.png", SAMPLE_BYTES["png"], goal="text_only").json()
    assert not any("picture caption" in w for w in body["result"]["warnings"])


@pytest.mark.parametrize(
    # describe_pictures=true is the plain picture option (tests/test_picture_options.py); turning it
    # off is still an expert override.
    "field, value", [("mode", "force_ocr"), ("engine", "nemotron-parse"), ("describe_pictures", "false"), ("include_crops", "false")]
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


# Every result shape the fake service has (long documents, a background job, have their own tests).
@pytest.mark.parametrize("scenario", [s for s in SUCCESS_SCENARIOS if s != "long_document"])
def test_each_result_shape_is_passed_through(client, fake_ocr, scenario):
    response = post(client, f"doc-{scenario}.png", SAMPLE_BYTES["png"], goal="accessible")
    assert response.status_code == 200
    assert fake_ocr.received[-1].scenario == scenario
    assert response.json()["result"]["page_count"] == load_fixture_json(scenario)["page_count"]


def test_service_failure_is_a_502(client):
    response = post(client, "x-failure.png", SAMPLE_BYTES["png"])
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "ocr_service_failed" and set(error) == {"code", "message"}
    assert "nemotron-parse request failed" in error["message"]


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
    assert "ocr_mode" not in body and "mock_scenarios" not in body
    assert body["supported_extensions"] == ["bmp", "jpeg", "jpg", "pdf", "png", "tif", "tiff", "webp"]
    assert [g["id"] for g in body["goals"]] == [
        "editable_copy", "text_only", "searchable_pdf", "tables", "key_information", "accessible"
    ]
    assert body["default_goal"] == "editable_copy"
    # Advanced settings default to on in development (the test settings use APP_ENV=development).
    assert body["expert_mode"] is True and body["modes"] == ["auto", "force_ocr", "text_layer"]
    assert body["engines"] == ["auto", "nemotron-parse", "nemoretriever-ocr"]


def test_missing_service_url_gives_configuration_error():
    with UserClient(create_app(make_settings(ocr_service_url=""))) as client:
        assert client.get("/api/health").json()["live_service_configured"] is False
        response = post(client, "a.pdf", SAMPLE_BYTES["pdf"])
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "live_service_not_configured"
