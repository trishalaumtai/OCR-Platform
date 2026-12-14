"""The picture options at upload: ``extract_pictures`` / ``describe_pictures`` (Priority 2 §A5).

They are plain options (not expert overrides): they work with EXPERT_MODE=false, they can only turn
options on, the searchable PDF goal ignores them, and a batch's documents use the batch's choices."""

from __future__ import annotations

import pytest

from app.main import create_app
from app.schemas.platform import ExpertOverrides, ExtractionGoal
from app.services.processing_policy import GOAL_POLICIES, PictureOptions, goal_catalogue, resolve_options

from .conftest import SAMPLE_BYTES, UserClient, follow, make_settings


def post(client, name="a.pdf", **form):
    data = SAMPLE_BYTES["png" if name.endswith(".png") else "pdf"]
    return follow(client, client.post("/api/ocr/process", files={"document": (name, data, "application/octet-stream")},
                                      data=form))


@pytest.fixture
def plain_client():
    """A server without expert options, as in production."""
    with UserClient(create_app(make_settings(expert_mode=False))) as client:
        yield client


# ── Policy ───────────────────────────────────────────────────────────────────


def test_picture_options_only_turn_options_on():
    both = PictureOptions(extract_pictures=True, describe_pictures=True)
    for goal in ExtractionGoal:
        plain = resolve_options(goal)
        options = resolve_options(goal, None, both)
        if goal is ExtractionGoal.searchable_pdf:
            assert options == plain  # ignored
        else:
            assert options.include_crops is True and options.describe_pictures is True
    # Unset / false never turns anything off.
    accessible = resolve_options(ExtractionGoal.accessible, None, PictureOptions())
    assert accessible.describe_pictures is True and accessible.include_crops is True
    assert resolve_options(ExtractionGoal.text_only, None, PictureOptions(extract_pictures=True)).describe_pictures is False


def test_picture_options_on_top_of_expert_overrides():
    options = resolve_options(
        ExtractionGoal.editable_copy, ExpertOverrides(include_crops=False), PictureOptions(extract_pictures=True)
    )
    assert options.include_crops is True


def test_from_values_and_stored():
    assert PictureOptions.from_values(None, None).is_empty()
    assert PictureOptions.from_values(False, False).is_empty()
    assert PictureOptions.from_values(True, None) == PictureOptions(extract_pictures=True)
    assert PictureOptions.from_stored({"extract_pictures": True, "describe_pictures": "yes"}) == PictureOptions(True, False)
    assert PictureOptions.from_stored(None).is_empty() and PictureOptions.from_stored([1]).is_empty()


def test_goal_catalogue_says_where_picture_options_are_offered():
    offered = {info.id: info.picture_options for info in goal_catalogue()}
    listed = [g for g in ExtractionGoal if GOAL_POLICIES[g].listed]
    assert offered == {goal: goal is not ExtractionGoal.searchable_pdf for goal in listed}
    assert all(GOAL_POLICIES[g].picture_options == offered[g] for g in listed)


def test_options_endpoint_lists_picture_options(plain_client):
    goals = {g["id"]: g for g in plain_client.get("/api/ocr/options").json()["goals"]}
    assert goals["searchable_pdf"]["picture_options"] is False
    assert all(goals[g]["picture_options"] for g in goals if g != "searchable_pdf")


# ── Single uploads ───────────────────────────────────────────────────────────


def test_options_reach_the_ocr_service_without_expert_mode(plain_client, fake_ocr):
    body = post(plain_client, goal="text_only", extract_pictures="true", describe_pictures="true").json()
    assert body["options"] == {"mode": None, "engine": None, "describe_pictures": True, "include_crops": True}
    assert body["expert_overrides_used"] is False
    sent = fake_ocr.received[-1]
    assert (sent.params["describe_pictures"], sent.params["include_crops"]) == ("true", "true")
    # Reopening the job shows the same resolved options.
    assert plain_client.get(f"/api/ocr/jobs/{body['job_id']}").json()["options"] == body["options"]


@pytest.mark.parametrize(
    "form, expected",
    [
        ({"extract_pictures": "true"}, ("false", "true")),
        ({"describe_pictures": "true"}, ("true", "false")),
        ({"extract_pictures": "false"}, ("false", "false")),  # false only means "not asked for"
        ({}, ("false", "false")),
    ],
)
def test_each_option_on_its_own(plain_client, fake_ocr, form, expected):
    response = post(plain_client, goal="tables", **form)
    assert response.status_code == 200, response.text
    sent = fake_ocr.received[-1]
    assert (sent.params["describe_pictures"], sent.params["include_crops"]) == expected


def test_described_pictures_come_back(plain_client):
    pictures = [
        e for p in post(plain_client, "scan-pictures.png", goal="text_only", extract_pictures="true",
                        describe_pictures="true").json()["result"]["pages"]
        for e in p["elements"] if e["type"] == "Picture"
    ]
    assert pictures and all(e["image_url"] for e in pictures) and any(e["description"] for e in pictures)


def test_options_never_turn_the_goal_off(plain_client, fake_ocr):
    post(plain_client, goal="accessible", extract_pictures="false")
    sent = fake_ocr.received[-1]
    assert (sent.params["describe_pictures"], sent.params["include_crops"]) == ("true", "true")


def test_searchable_pdf_ignores_them(plain_client, fake_ocr):
    body = post(plain_client, goal="searchable_pdf", extract_pictures="true", describe_pictures="true").json()
    assert (body["options"]["describe_pictures"], body["options"]["include_crops"]) == (False, False)
    sent = fake_ocr.received[-1]
    assert (sent.params["describe_pictures"], sent.params["include_crops"]) == ("false", "false")


def test_turning_descriptions_off_is_still_an_expert_option(plain_client):
    response = post(plain_client, goal="accessible", describe_pictures="false")
    assert response.status_code == 422 and response.json()["error"]["code"] == "expert_options_disabled"


def test_invalid_values_are_rejected(plain_client):
    response = post(plain_client, extract_pictures="sometimes")
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"


def test_stored_on_the_job(plain_client):
    import asyncio

    body = post(plain_client, goal="tables", extract_pictures="true").json()
    job = asyncio.run(plain_client.app.state.store.get_job(body["job_id"]))
    assert job["options"]["include_crops"] is True and job["options"]["describe_pictures"] is False
    assert job["picture_options"] == {"extract_pictures": True, "describe_pictures": False}
    assert job["expert_overrides_used"] is False
    plain = post(plain_client, goal="tables").json()
    assert "picture_options" not in asyncio.run(plain_client.app.state.store.get_job(plain["job_id"]))


# ── Batches ──────────────────────────────────────────────────────────────────


def new_batch(client, goal="text_only", planned=2, **extra):
    return client.post("/api/ocr/batches", json={"goal": goal, "planned_documents": planned, **extra})


def test_batch_options_apply_to_every_document(plain_client, fake_ocr):
    created = new_batch(plain_client, extract_pictures=True, describe_pictures=True)
    assert created.status_code == 201, created.text
    batch_id = created.json()["batch_id"]
    for name in ("one.pdf", "two.pdf"):
        # The form's own picture fields do not change a batch document: the batch decides.
        body = post(plain_client, name, batch_id=batch_id, extract_pictures="false").json()
        assert (body["options"]["describe_pictures"], body["options"]["include_crops"]) == (True, True)
    assert [(r.params["describe_pictures"], r.params["include_crops"]) for r in fake_ocr.received[-2:]] == [
        ("true", "true"), ("true", "true")
    ]


def test_batch_without_options_keeps_the_goal(plain_client, fake_ocr):
    batch_id = new_batch(plain_client).json()["batch_id"]
    post(plain_client, batch_id=batch_id, extract_pictures="true", describe_pictures="true")
    assert (fake_ocr.received[-1].params["describe_pictures"], fake_ocr.received[-1].params["include_crops"]) == (
        "false", "false"
    )


def test_batch_searchable_pdf_ignores_them(plain_client, fake_ocr):
    batch_id = new_batch(plain_client, goal="searchable_pdf", extract_pictures=True).json()["batch_id"]
    post(plain_client, batch_id=batch_id)
    assert fake_ocr.received[-1].params["include_crops"] == "false"


def test_batch_rejects_bad_values(plain_client):
    response = new_batch(plain_client, extract_pictures="often")
    assert response.status_code == 422
