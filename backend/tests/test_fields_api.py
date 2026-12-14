"""Key information through the API: the key_information goal (uploads and batches), extraction when a
job finishes (directly, as a background service job, after a retry), ``POST .../fields/extract``,
``PUT .../fields/corrections``, ownership, validation and retention. Synthetic documents only."""

from __future__ import annotations

import asyncio
import logging

import pytest

from app.main import create_app

from .conftest import SAMPLE_BYTES, UserClient, follow, make_settings, run_sql
from .fakes import ocr_service as fake_module
from .fakes.ocr_service import scenario_for_filename


def run(coroutine):
    return asyncio.run(coroutine)


def post(client, name="keyinfo-invoice.pdf", goal="key_information", data=None):
    form = {"goal": goal, **(data or {})}
    if name.endswith(".png"):
        file = (name, SAMPLE_BYTES["png"], "image/png")
    else:
        file = (name, SAMPLE_BYTES["pdf"], "application/pdf")
    return client.post("/api/ocr/process", files={"document": file}, data=form)


def upload(client, name="keyinfo-invoice.pdf", goal="key_information", data=None):
    return follow(client, post(client, name, goal, data))


def done(client, name="keyinfo-invoice.pdf", goal="key_information", data=None) -> dict:
    response = upload(client, name, goal, data)
    assert response.status_code == 200, response.text
    return response.json()


def stored(client, job_id: str) -> dict:
    return run(client.app.state.store.get_job(job_id))


def error_of(response):
    return response.status_code, response.json()["error"]["code"]


def values(fields: dict) -> dict[str, list[str]]:
    return {item["key"]: [v["value"] for v in item["values"]] for item in fields["items"]}


def user_value(text: str, source: str = "user") -> dict:
    return {"value": text, "normalized": None, "page": None, "element": None, "evidence": None, "source": source}


# ── The fake service's key-information scenarios ─────────────────────────────


@pytest.mark.parametrize(
    ("filename", "scenario"),
    [("keyinfo-invoice.pdf", "invoice"), ("invoice.pdf", "invoice"), ("Invoice-Table.pdf", "table"),
     ("invoice-table.pdf", "table"), ("receipt.png", "receipt"), ("application-form.pdf", "application_form"),
     ("injection.pdf", "injection"), ("formula.png", "formula"), ("form.pdf", "standard")],
)
def test_key_information_scenarios_are_picked_by_file_name(filename, scenario):
    assert scenario_for_filename(filename) == scenario


# ── Upload with the goal ──────────────────────────────────────────────────────


def test_upload_with_the_goal_extracts_key_information(client):
    body = done(client, data={"field_category": "invoice", "custom_field": ["Student ID", " student id "]})
    assert body["goal"] == "key_information"
    fields = body["fields"]
    assert fields["category"] == "invoice" and fields["custom_fields"] == ["Student ID"]
    found = values(fields)
    assert found["invoice_number"] == ["INV-2024-001"] and found["total_amount"] == ["RM 1,350.00"]
    assert found["custom:1"] == []
    assert len(fields["line_items"]["rows"]) == 3 and fields["line_items"]["corrected"] is False
    assert all(item["corrected"] is False for item in fields["items"])
    job = stored(client, body["job_id"])
    assert job["field_request"] == {"category": "invoice", "custom_fields": ["Student ID"]}
    assert job["fields"]["method"] == "rules" and "field_corrections" not in job
    # The OCR result itself is unchanged.
    assert body["result"]["pages"][0]["elements"][2]["text"].startswith("Invoice No: INV-2024-001")
    # Opening it again gives the same key information.
    assert client.get(f"/api/ocr/jobs/{body['job_id']}").json()["fields"] == fields


def test_the_goal_is_not_offered_but_uploads_with_it_still_work(client):
    # Removed from the upload page (client decision, 2026-12-14); stored jobs and API clients
    # that still send it keep working, and every document can find key information later.
    goals = {g["id"] for g in client.get("/api/ocr/options").json()["goals"]}
    assert "key_information" not in goals
    body = done(client, "receipt.png")
    assert body["goal"] == "key_information" and body["fields"]["category"] == "general"


def test_default_category_is_general(client):
    body = done(client, "receipt.png")
    assert body["fields"]["category"] == "general"
    assert "Kedai Runcit Contoh Sdn Bhd" in values(body["fields"])["organisations"]
    assert body["fields"]["line_items"] is None


def test_other_goals_ignore_the_field_options(client):
    body = done(client, goal="text_only", data={"field_category": "nonsense", "custom_field": ["x" * 100]})
    assert body["fields"] is None
    assert "field_request" not in stored(client, body["job_id"]) and "fields" not in stored(client, body["job_id"])


@pytest.mark.parametrize(
    "data",
    [{"field_category": "passport"}, {"custom_field": ["x" * 61]}, {"custom_field": [f"F{n}" for n in range(21)]}],
)
def test_invalid_field_options_are_refused_before_anything_is_stored(client, fake_ocr, data):
    assert error_of(post(client, data=data)) == (422, "invalid_request")
    assert fake_ocr.calls == 0 and client.get("/api/ocr/jobs").json() == []


def test_batch_documents_use_the_batch_request(client):
    batch = client.post(
        "/api/ocr/batches",
        json={"goal": "key_information", "planned_documents": 2, "field_category": "receipt",
              "custom_fields": ["Cashier"]},
    )
    assert batch.status_code == 201, batch.text
    batch_id = batch.json()["batch_id"]
    assert "field_category" not in batch.json()  # the batch summary is unchanged
    # The upload's own options are ignored inside a batch.
    body = done(client, "receipt.png", goal="text_only",
                data={"batch_id": batch_id, "field_category": "invoice", "custom_field": ["Other"]})
    assert body["goal"] == "key_information"
    assert body["fields"]["category"] == "receipt" and body["fields"]["custom_fields"] == ["Cashier"]
    assert values(body["fields"])["custom:1"] == ["01"] and values(body["fields"])["total_amount"] == ["RM 20.14"]
    listed = client.get(f"/api/ocr/batches/{batch_id}").json()["items"][0]
    assert "fields" not in listed and "field_request" not in listed


@pytest.mark.parametrize(
    "extra", [{"field_category": "passport"}, {"custom_fields": ["x" * 61]}, {"custom_fields": ["a"] * 21}]
)
def test_invalid_batch_requests_are_refused(client, extra):
    response = client.post("/api/ocr/batches", json={"goal": "key_information", "planned_documents": 1, **extra})
    assert error_of(response) == (422, "invalid_request")


def test_a_background_service_job_gets_its_key_information(fake_ocr):
    clock = [1000.0]
    fake_ocr.clock, fake_ocr.job_seconds = (lambda: clock[0]), 1
    with UserClient(create_app(make_settings())) as client:
        accepted = post(client, "long_document.pdf")
        job_id = follow(client, accepted).json()["job_id"]
        assert stored(client, job_id)["status"] == "processing"
        clock[0] += 10  # the service's job is done; the browser's poll stores the result
        body = client.get(f"/api/ocr/jobs/{job_id}").json()
    assert body["fields"]["category"] == "general" and body["fields"]["items"]


def test_a_retried_job_gets_its_key_information(client, monkeypatch):
    real = fake_module.scenario_for_filename
    monkeypatch.setattr(fake_module, "scenario_for_filename", lambda name: "failure")
    failed = upload(client, data={"field_category": "invoice"})
    assert failed.status_code == 502
    job_id = client.get("/api/ocr/jobs").json()[0]["job_id"]
    monkeypatch.setattr(fake_module, "scenario_for_filename", real)
    retried = follow(client, client.post(f"/api/ocr/jobs/{job_id}/retry"))
    assert retried.status_code == 200, retried.text
    assert values(retried.json()["fields"])["invoice_number"] == ["INV-2024-001"]


def test_a_failure_in_the_rules_never_fails_the_job(client, monkeypatch, caplog):
    from app.services import key_information

    def broken(*args, **kwargs):
        raise RuntimeError("PRIVATE_FIELD_SENTINEL_1")

    monkeypatch.setattr(key_information, "extract_fields", broken)
    caplog.set_level(logging.DEBUG)
    body = done(client)
    assert body["fields"] is None and body["result"]["pages"]
    assert "RuntimeError" in caplog.text or any(
        getattr(r, "error", None) == "RuntimeError" for r in caplog.records
    )
    assert "PRIVATE_FIELD_SENTINEL_1" not in caplog.text
    assert not any("PRIVATE_FIELD_SENTINEL_1" in str(vars(r)) for r in caplog.records)


# ── POST /fields/extract ──────────────────────────────────────────────────────


def test_extract_works_for_any_goal_and_is_shown_with_the_job(client):
    body = done(client, goal="text_only")
    assert body["fields"] is None
    response = client.post(f"/api/ocr/jobs/{body['job_id']}/fields/extract", json={"category": "invoice"})
    assert response.status_code == 200, response.text
    fields = response.json()
    assert fields["category"] == "invoice" and values(fields)["invoice_number"] == ["INV-2024-001"]
    assert client.get(f"/api/ocr/jobs/{body['job_id']}").json()["fields"] == fields
    job = stored(client, body["job_id"])
    assert job["field_request"] == {"category": "invoice", "custom_fields": []} and job["goal"] == "text_only"
    # The default is the general category.
    general = client.post(f"/api/ocr/jobs/{body['job_id']}/fields/extract", json={}).json()
    assert general["category"] == "general"


def test_extract_uses_the_text_corrections(client):
    body = done(client, goal="text_only")
    client.put(f"/api/ocr/jobs/{body['job_id']}/corrections",
               json={"corrections": {"0:2": "Invoice No: INV-2024-777"}})
    fields = client.post(f"/api/ocr/jobs/{body['job_id']}/fields/extract", json={"category": "invoice"}).json()
    assert values(fields)["invoice_number"] == ["INV-2024-777"]


def test_extract_keeps_corrections_of_fields_that_still_exist(client):
    job_id = done(client, data={"field_category": "invoice"})["job_id"]
    corrections = {"invoice_number": {"values": [user_value("INV-FIXED")]}, "line_items": {"rows": []}}
    assert client.put(f"/api/ocr/jobs/{job_id}/fields/corrections", json={"corrections": corrections}).status_code == 200
    again = client.post(f"/api/ocr/jobs/{job_id}/fields/extract",
                        json={"category": "invoice", "custom_fields": ["Student ID"]}).json()
    assert values(again)["invoice_number"] == ["INV-FIXED"]
    assert again["line_items"]["rows"] == [] and again["line_items"]["corrected"] is True
    # Another category: the correction no longer applies and is dropped.
    general = client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={"category": "general"}).json()
    assert all(not item["corrected"] for item in general["items"])
    assert stored(client, job_id)["field_corrections"] == {}


def test_extract_needs_a_finished_job_of_this_user(fake_ocr):
    fake_ocr.job_seconds = 10_000  # a long document stays processing
    with UserClient(create_app(make_settings())) as alice, UserClient(alice.app) as bob:
        job_id = done(alice)["job_id"]
        assert error_of(bob.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={})) == (404, "job_not_found")
        assert error_of(alice.post("/api/ocr/jobs/not-a-job/fields/extract", json={})) == (404, "job_not_found")
        pending = follow(alice, post(alice, "long_document.pdf")).json()["job_id"]
        assert error_of(alice.post(f"/api/ocr/jobs/{pending}/fields/extract", json={})) == (409, "job_not_done")
        assert error_of(alice.put(f"/api/ocr/jobs/{pending}/fields/corrections", json={"corrections": {}})) == (
            409, "fields_not_extracted"
        )
        # Bob's attempts changed nothing.
        assert stored(alice, job_id)["field_request"]["category"] == "general"


@pytest.mark.parametrize(
    "body",
    [{"category": "passport"}, {"category": "invoice", "custom_fields": ["x" * 61]},
     {"custom_fields": [f"F{n}" for n in range(21)]}, {"category": "invoice", "extra": 1},
     {"custom_fields": "Student ID"}],
)
def test_extract_validation(client, body):
    job_id = done(client)["job_id"]
    assert error_of(client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json=body)) == (422, "invalid_request")


def test_extract_is_rate_limited():
    with UserClient(create_app(make_settings(export_rate_limit_per_minute=2))) as client:
        job_id = done(client)["job_id"]
        for _ in range(2):
            assert client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={}).status_code == 200
        response = client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={})
        assert error_of(response) == (429, "rate_limited") and response.headers["Retry-After"]


# ── PUT /fields/corrections ───────────────────────────────────────────────────


def test_corrections_replace_the_whole_map(client):
    job_id = done(client, data={"field_category": "invoice", "custom_field": ["Student ID"]})["job_id"]
    corrections = {
        "invoice_number": {"values": [user_value("INV-FIXED")]},
        "due_date": {"values": []},  # "not in the document"
        "custom:1": {"values": [{**user_value("S-0042", "ai_inferred")}]},
        "line_items": {"rows": [{"description": "Pen", "quantity": "1", "unit_price": None, "amount": "1.00",
                                 "page": 0, "table": 1}]},
    }
    response = client.put(f"/api/ocr/jobs/{job_id}/fields/corrections", json={"corrections": corrections})
    assert response.status_code == 200, response.text
    by_key = {item["key"]: item for item in response.json()["items"]}
    assert by_key["invoice_number"]["values"][0]["value"] == "INV-FIXED" and by_key["invoice_number"]["corrected"]
    assert by_key["invoice_number"]["original_values"][0]["value"] == "INV-2024-001"
    assert by_key["due_date"]["status"] == "missing" and by_key["due_date"]["values"] == []
    assert by_key["custom:1"]["values"][0]["source"] == "ai_inferred"
    assert response.json()["line_items"]["rows"][0]["description"] == "Pen"
    assert client.get(f"/api/ocr/jobs/{job_id}").json()["fields"] == response.json()
    # The rule output is never changed.
    assert stored(client, job_id)["fields"]["items"][0]["values"][0]["value"] == "INV-2024-001"
    # A new map replaces the old one: an empty map resets every field.
    reset = client.put(f"/api/ocr/jobs/{job_id}/fields/corrections", json={"corrections": {}}).json()
    assert not any(item["corrected"] for item in reset["items"]) and not reset["line_items"]["corrected"]


@pytest.mark.parametrize(
    "corrections",
    [
        {"unknown_field": {"values": []}},
        {"names": {"values": []}},  # a general field, but this job is an invoice
        {"invoice_number": {"values": [user_value("A"), user_value("B")]}},  # one value only
        {"invoice_number": {"values": [user_value("A", "document")]}},  # not a correction source
        {"invoice_number": {"values": [user_value("")]}},
        {"invoice_number": {"values": [user_value("x" * 501)]}},
        {"invoice_number": {"values": [{**user_value("A"), "evidence": "e" * 301}]}},
        {"invoice_number": {"values": [{**user_value("A"), "page": -1}]}},
        {"invoice_number": {"values": [{**user_value("A"), "owner": "someone"}]}},
        {"invoice_number": {"values": [user_value("A")] * 51}},
        {"invoice_number": {"rows": []}},
        {"line_items": {"values": []}},
    ],
)
def test_invalid_corrections_are_refused(client, corrections):
    job_id = done(client, data={"field_category": "invoice"})["job_id"]
    response = client.put(f"/api/ocr/jobs/{job_id}/fields/corrections", json={"corrections": corrections})
    assert error_of(response) == (422, "invalid_request")
    assert "field_corrections" not in stored(client, job_id)


def test_multiple_fields_take_several_values(client):
    job_id = done(client)["job_id"]
    response = client.put(f"/api/ocr/jobs/{job_id}/fields/corrections",
                          json={"corrections": {"names": {"values": [user_value("A"), user_value("B")]}}})
    assert response.status_code == 200
    assert values(response.json())["names"] == ["A", "B"]


def test_line_items_cannot_be_corrected_when_there_are_none(client):
    job_id = done(client)["job_id"]  # general: no line items
    response = client.put(f"/api/ocr/jobs/{job_id}/fields/corrections", json={"corrections": {"line_items": {"rows": []}}})
    assert error_of(response) == (422, "invalid_request")


def test_corrections_need_extracted_fields_and_ownership(client):
    plain = done(client, goal="text_only")["job_id"]
    response = client.put(f"/api/ocr/jobs/{plain}/fields/corrections", json={"corrections": {}})
    assert error_of(response) == (409, "fields_not_extracted")
    job_id = done(client)["job_id"]
    with UserClient(client.app) as mallory:
        response = mallory.put(f"/api/ocr/jobs/{job_id}/fields/corrections",
                               json={"corrections": {"names": {"values": [user_value("X")]}}})
        assert error_of(response) == (404, "job_not_found")
        assert error_of(mallory.get(f"/api/ocr/jobs/{job_id}")) == (404, "job_not_found")
    assert "field_corrections" not in stored(client, job_id)


# ── Retention ─────────────────────────────────────────────────────────────────


def test_deleting_a_job_deletes_its_key_information(client):
    job_id = done(client, data={"field_category": "invoice"})["job_id"]
    client.put(f"/api/ocr/jobs/{job_id}/fields/corrections",
               json={"corrections": {"invoice_number": {"values": [user_value("INV-FIXED")]}}})
    (row,) = run_sql(client.app, "SELECT body FROM documents WHERE id = %s", (job_id,))
    # Everything lives in the job's own row: nothing is stored anywhere else.
    assert {"fields", "field_request", "field_corrections"} <= set(row["body"])
    assert client.delete(f"/api/ocr/jobs/{job_id}").status_code == 200
    assert run_sql(client.app, "SELECT count(*) AS n FROM documents")[0]["n"] == 0
    dump = str(run_sql(client.app, "SELECT body FROM batches")) + str(run_sql(client.app, "SELECT body FROM exports"))
    assert "INV-FIXED" not in dump and "INV-2024-001" not in dump
    assert error_of(client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={})) == (404, "job_not_found")


def test_expired_jobs_take_their_key_information_with_them(client):
    job_id = done(client)["job_id"]
    run_sql(client.app, "UPDATE documents SET body = body || '{\"expires_at\": \"2000-01-01T00:00:00.000000Z\"}'::jsonb")
    assert error_of(client.get(f"/api/ocr/jobs/{job_id}")) == (404, "job_not_found")
    assert error_of(client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={})) == (404, "job_not_found")
    deleted = run(client.app.state.store.take_expired())
    assert [job["id"] for job in deleted] == [job_id]
    assert "fields" not in deleted[0]  # listings and deletions never carry the values
    assert run_sql(client.app, "SELECT count(*) AS n FROM documents")[0]["n"] == 0


def test_my_documents_list_carries_no_field_values(client):
    done(client, data={"field_category": "invoice"})
    (listed,) = client.get("/api/ocr/jobs").json()
    assert "INV-2024-001" not in str(listed)
