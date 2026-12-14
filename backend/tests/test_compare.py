"""Document comparison (P2 contract §C): the deterministic ``POST /api/ocr/compare`` and the AI
explanation tool ``compare`` (consent, ownership of the other document, page citations, deletion
cascade and expiry). Synthetic documents only; the model is the fake Ollama or a scripted client.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid

import pytest

from app.main import create_app
from app.services import compare as compare_module
from app.services.compare import compare_jobs, compact_text
from app.services.llm.base import LlmAvailability
from app.services.llm.prompt import DOC_END, DOC_START

from .conftest import UserClient, make_settings, run_sql

# ── helpers ──────────────────────────────────────────────────────────────────


def element(kind: str, text: str) -> dict:
    return {"type": kind, "text": text, "bbox": None, "description": "", "confidence": None, "image_url": None,
            "raw_type": None, "truncated": False}


def ocr_result(pages: list[list[tuple[str, str]]], name: str = "doc.pdf") -> dict:
    return {
        "document_name": name,
        "page_count": len(pages),
        "mode_used": "auto",
        "job_id": "result-1",
        "pages": [
            {"page_number": n, "text_layer_available": True, "quality": "ok",
             "elements": [element(kind, text) for kind, text in elements]}
            for n, elements in enumerate(pages)
        ],
    }


def add_job(client, pages, *, status: str = "done", name: str = "doc.pdf", **fields) -> str:  # noqa: ANN001
    user = client.app.state.accounts.find_user(client.username)
    store = client.app.state.store
    job_id = uuid.uuid4().hex
    job = store.new_job(job_id, owner=f"user:{user['id']}", user_id=user["id"], status=status, goal="editable_copy",
                        file={"name": name, "size_bytes": 1}, result=ocr_result(pages, name),
                        pages=len(pages), **fields)
    asyncio.run(store.create_job(job))
    return job_id


def as_job(pages, job_id: str = "j") -> dict:  # noqa: ANN001
    return {"id": job_id, "goal": "editable_copy", "status": "done", "pages": len(pages), "result": ocr_result(pages)}


def post_compare(client, first: str, second: str):  # noqa: ANN001
    return client.post("/api/ocr/compare", json={"first": first, "second": second})


def error_of(response) -> tuple[int, str]:  # noqa: ANN001
    return response.status_code, response.json()["error"]["code"]


TABLE_V1 = (r"\begin{tabular}{|l|r|r|}\hline Item & Qty & Amount \\ \hline Paper & 2 & RM 10.00 \\ "
            r"Ink & 1 & RM 25.00 \\ \hline\end{tabular}")
TABLE_V2 = (r"\begin{tabular}{|l|r|r|}\hline Item & Qty & Amount \\ \hline Paper & 2 & RM 10.00 \\ "
            r"Ink & 1 & RM 28.00 \\ Stapler & 3 & RM 36.00 \\ \hline\end{tabular}")

INVOICE_V1 = [
    [("Title", "Invoice"),
     ("Text", "Invoice No: INV-2024-001"),
     ("Text", "Invoice Date: 15/03/2024"),
     ("Section-header", "Payment Terms"),
     ("Text", "Payment is due within 30 days."),
     ("Table", TABLE_V1),
     ("Text", "Total: RM 35.00")],
]
INVOICE_V2 = [
    [("Title", "Invoice"),
     ("Text", "Invoice No: INV-2024-001"),
     ("Text", "Invoice Date: 18/03/2024"),
     ("Text", "Payment is due within 30 days."),
     ("Table", TABLE_V2),
     ("Text", "Total: RM 74.00"),
     ("Text", "Thank you for your business.")],
]


def changes_of(comparison: dict, op: str) -> list[dict]:
    return [c for c in comparison["changes"] if c["op"] == op]


# ── the deterministic comparison ────────────────────────────────────────────


def test_invoice_versions_are_compared():
    with UserClient(create_app(make_settings())) as client:
        first = add_job(client, INVOICE_V1, name="invoice-v1.pdf")
        second = add_job(client, INVOICE_V2, name="invoice-v2.pdf")
        response = post_compare(client, first, second)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["v"] == 1 and result["identical"] is False and result["truncated"] is False
    assert result["first"]["job_id"] == first and result["first"]["name"] == "invoice-v1.pdf"
    assert result["second"] == {**result["second"], "job_id": second, "pages": 1, "goal": "editable_copy"}
    assert set(result["first"]) == {"job_id", "name", "pages", "goal", "completed_at"}

    changed = {c["first"]["text"]: c for c in changes_of(result, "changed")}
    # Price changed (a table row), date changed, total changed.
    assert changed["Ink | 1 | RM 25.00"]["second"]["text"] == "Ink | 1 | RM 28.00"
    assert changed["Invoice Date: 15/03/2024"]["second"]["text"] == "Invoice Date: 18/03/2024"
    assert changed["Total: RM 35.00"]["segments"] == [
        {"op": "equal", "text": "Total: RM "}, {"op": "delete", "text": "35.00"}, {"op": "insert", "text": "74.00"},
    ]
    added = [c["second"]["text"] for c in changes_of(result, "added")]
    assert added == ["Stapler | 3 | RM 36.00", "Thank you for your business."]  # a table row and a line
    assert [c["first"] for c in changes_of(result, "removed")] == [{"page": 0, "text": "Payment Terms"}]
    assert result["changes"][0] == {"op": "equal", "count": 2}
    assert result["summary"] == {"added": 2, "removed": 1, "changed": 3, "unchanged": 5, "numbers": 2, "dates": 1,
                                 "structure": 2}

    assert [(n["first"], n["second"]) for n in result["numbers"]] == [("RM 25.00", "RM 28.00"), ("RM 35.00", "RM 74.00")]
    assert result["numbers"][1] == {"first": "RM 35.00", "second": "RM 74.00", "first_page": 0, "second_page": 0,
                                    "context": "Total: RM 74.00"}
    assert result["dates"] == [{"first": "15/03/2024", "second": "18/03/2024", "first_normalized": "2024-03-15",
                                "second_normalized": "2024-03-18", "first_page": 0, "second_page": 0,
                                "context": "Invoice Date: 18/03/2024"}]
    assert result["structure"] == [
        {"kind": "headings", "first": ["Payment Terms"], "second": [], "detail": None},
        {"kind": "table_shape", "first": "3×3", "second": "4×3", "detail": "1"},
    ]
    assert result["fields"] is None  # no key information on either document


def test_key_information_differences_are_listed():
    with UserClient(create_app(make_settings())) as client:
        first = add_job(client, INVOICE_V1)
        second = add_job(client, INVOICE_V2)
        unextracted = add_job(client, INVOICE_V2)
        for job_id in (first, second):
            extracted = client.post(f"/api/ocr/jobs/{job_id}/fields/extract", json={"category": "invoice"})
            assert extracted.status_code == 200, extracted.text
        result = post_compare(client, first, second).json()
        one_sided = post_compare(client, first, unextracted).json()
    fields = {f["key"]: f for f in result["fields"]}
    assert fields["invoice_date"]["first"] == ["15/03/2024"] and fields["invoice_date"]["second"] == ["18/03/2024"]
    assert fields["invoice_date"]["label"] == {"en": "Invoice date", "ms": "Tarikh invois"}
    assert "invoice_number" not in fields  # only differing fields
    assert one_sided["fields"] is None


def test_identical_documents():
    with UserClient(create_app(make_settings())) as client:
        first = add_job(client, INVOICE_V1)
        second = add_job(client, INVOICE_V1)
        result = post_compare(client, first, second).json()
    assert result["identical"] is True
    assert result["changes"] == [{"op": "equal", "count": 9}]
    assert result["summary"] == {"added": 0, "removed": 0, "changed": 0, "unchanged": 9, "numbers": 0, "dates": 0,
                                 "structure": 0}
    assert result["numbers"] == [] and result["dates"] == [] and result["structure"] == []


def test_whitespace_and_case_are_ignored():
    first = as_job([[("Text", "Payment  is DUE\nwithin 30 days.")]])
    second = as_job([[("Text", "payment is due"), ("Text", "Within 30   days.")]])
    assert compare_jobs(first, second)["identical"] is True


def test_corrections_are_compared_not_the_original_text():
    with UserClient(create_app(make_settings())) as client:
        first = add_job(client, INVOICE_V1)
        second = add_job(client, INVOICE_V1)
        assert client.put(f"/api/ocr/jobs/{second}/corrections",
                          json={"corrections": {"0:6": "Total: RM 36.00"}}).status_code == 204
        result = post_compare(client, first, second).json()
    assert [(n["first"], n["second"]) for n in result["numbers"]] == [("RM 35.00", "RM 36.00")]


def test_same_document_is_422():
    with UserClient(create_app(make_settings())) as client:
        job_id = add_job(client, INVOICE_V1)
        assert error_of(post_compare(client, job_id, job_id)) == (422, "same_document")


def test_other_users_and_unknown_documents_are_404():
    app = create_app(make_settings())
    with UserClient(app) as owner, UserClient(app) as other:
        mine = add_job(owner, INVOICE_V1)
        theirs = add_job(other, INVOICE_V2)
        assert error_of(post_compare(owner, mine, theirs)) == (404, "job_not_found")
        assert error_of(post_compare(owner, theirs, mine)) == (404, "job_not_found")
        assert error_of(post_compare(owner, mine, "unknown-id")) == (404, "job_not_found")
        assert post_compare(other, theirs, add_job(other, INVOICE_V1)).status_code == 200


def test_unfinished_document_is_409():
    with UserClient(create_app(make_settings())) as client:
        done = add_job(client, INVOICE_V1)
        queued = add_job(client, INVOICE_V2, status="queued")
        assert error_of(post_compare(client, done, queued)) == (409, "job_not_done")
        assert error_of(post_compare(client, queued, done)) == (409, "job_not_done")


@pytest.mark.parametrize("body", [{"first": "a"}, {"first": "a", "second": "b", "extra": 1},
                                  {"first": "a/b", "second": "c"}, {"first": "", "second": "c"}])
def test_invalid_body_is_422(body):
    with UserClient(create_app(make_settings())) as client:
        assert error_of(client.post("/api/ocr/compare", json=body)) == (422, "invalid_request")


def test_needs_sign_in():
    from fastapi.testclient import TestClient

    with TestClient(create_app(make_settings())) as anonymous:
        assert anonymous.post("/api/ocr/compare", json={"first": "a", "second": "b"}).status_code == 401


def test_rate_limit_is_shared_with_downloads():
    with UserClient(create_app(make_settings(export_rate_limit_per_minute=2))) as client:
        first, second = add_job(client, INVOICE_V1), add_job(client, INVOICE_V2)
        for _ in range(2):
            assert post_compare(client, first, second).status_code == 200
        response = post_compare(client, first, second)
    assert error_of(response) == (429, "rate_limited") and response.headers["Retry-After"]


def test_truncation_of_lines_and_changes(monkeypatch):
    monkeypatch.setattr(compare_module, "MAX_LINES", 10)
    first = as_job([[("Text", f"Line {n} of the first document") for n in range(15)]])
    second = as_job([[("Text", f"Line {n} of the first document") for n in range(15)]])
    result = compare_jobs(first, second)
    assert result["truncated"] is True and result["summary"]["unchanged"] == 10
    assert result["identical"] is True  # all lines are the same, also beyond the limit

    second["result"]["pages"][0]["elements"][12]["text"] = "Something else entirely"
    result = compare_jobs(first, second)
    assert result["truncated"] is True and result["identical"] is False and result["summary"]["changed"] == 0

    monkeypatch.setattr(compare_module, "MAX_LINES", 20_000)
    monkeypatch.setattr(compare_module, "MAX_CHANGES", 3)
    many = as_job([[("Text", f"Added line number {n}") for n in range(10)]])
    result = compare_jobs(as_job([[("Text", "Only line")]]), many)
    assert result["truncated"] is True and len(result["changes"]) == 3
    assert result["summary"]["added"] == 10 and result["summary"]["removed"] == 1  # counts stay complete


def test_long_text_is_clipped():
    long_a, long_b = "word " * 400 + "end", "word " * 400 + "finish"
    result = compare_jobs(as_job([[("Text", long_a)]]), as_job([[("Text", long_b)]]))
    change = result["changes"][-1]
    assert len(change["first"]["text"]) <= 1001 and change["first"]["text"].endswith("…")


def test_dissimilar_lines_are_removed_and_added():
    first = as_job([[("Text", "Heading"), ("Text", "The quick brown fox jumps"), ("Text", "Footer")]])
    second = as_job([[("Text", "Heading"), ("Text", "Completely unrelated sentence here"), ("Text", "Footer")]])
    result = compare_jobs(first, second)
    assert [c["op"] for c in result["changes"]] == ["equal", "removed", "added", "equal"]


def test_inserted_line_inside_a_changed_block_keeps_later_pairs():
    first = as_job([[("Text", "Ink 1 RM 25.00"), ("Text", "Total: RM 35.00")]])
    second = as_job([[("Text", "Ink 1 RM 28.00"), ("Text", "Stapler 3 RM 36.00"), ("Text", "Total: RM 74.00")]])
    result = compare_jobs(first, second)
    assert [c["op"] for c in result["changes"]] == ["changed", "added", "changed"]


def test_numbers_ignore_dates_and_codes():
    first = as_job([[("Text", "Ref INV-2024-001 dated 01/02/2024: 15% of RM 1,200.00 for 3 items")]])
    second = as_job([[("Text", "Ref INV-2024-002 dated 01/02/2025: 18% of RM 1,250.00 for 3 items")]])
    result = compare_jobs(first, second)
    assert [(n["first"], n["second"]) for n in result["numbers"]] == [("15%", "18%"), ("RM 1,200.00", "RM 1,250.00")]
    assert [(d["first"], d["second"]) for d in result["dates"]] == [("01/02/2024", "01/02/2025")]
    assert result["dates"][0]["first_normalized"] is None  # ambiguous day/month: never guessed
    same_value = compare_jobs(as_job([[("Text", "Total RM1250.00 due")]]), as_job([[("Text", "Total RM 1,250.00 now")]]))
    assert same_value["numbers"] == []


def test_structure_counts_pages_pictures_and_formulas():
    first = as_job([[("Text", "A"), ("Picture", ""), ("Formula", "x^2")]])
    second = as_job([[("Text", "A")], [("Section-header", "New part"), ("Table", TABLE_V1)]])
    kinds = {s["kind"]: s for s in compare_jobs(first, second)["structure"]}
    assert kinds["pages"] == {"kind": "pages", "first": 1, "second": 2, "detail": None}
    assert kinds["pictures"]["first"] == 1 and kinds["pictures"]["second"] == 0
    assert kinds["formulas"]["first"] == 1 and kinds["tables"]["second"] == 1
    assert kinds["headings"] == {"kind": "headings", "first": [], "second": ["New part"], "detail": None}


def test_empty_documents_compare_as_identical():
    result = compare_jobs(as_job([[]]), as_job([[]]))
    assert result["identical"] is True and result["changes"] == []


def test_nothing_from_the_documents_is_logged(caplog):
    caplog.set_level(logging.DEBUG)
    with UserClient(create_app(make_settings())) as client:
        first = add_job(client, INVOICE_V1, name="secret-name-v1.pdf")
        second = add_job(client, INVOICE_V2, name="secret-name-v2.pdf")
        assert post_compare(client, first, second).status_code == 200
        post_compare(client, first, first)
    logged = caplog.text + " ".join(json.dumps(getattr(r, "__dict__", {}), default=str) for r in caplog.records)
    for secret in ("secret-name", "Stapler", "RM 74.00", "Payment Terms"):
        assert secret not in logged


# ── the AI explanation (tool "compare") ─────────────────────────────────────


def ai_app(**overrides) -> UserClient:
    return UserClient(create_app(make_settings(llm_enabled=True, **overrides)))


def start(client, job_id: str, other: str | None, **body):  # noqa: ANN001
    params = {"other": other} if other is not None else {}
    payload = {"tool": "compare", "consent": True, "language": "en", "params": params, **body}
    return client.post(f"/api/ocr/jobs/{job_id}/ai", json=payload)


def wait(client, job_id: str, task_id: str, timeout: float = 15.0) -> dict:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while True:
        task = client.get(f"/api/ocr/jobs/{job_id}/ai/{task_id}").json()
        if task["status"] in ("done", "failed"):
            return task
        assert time.monotonic() < deadline, f"task still {task['status']}"
        time.sleep(0.02)


def run_compare(client, job_id: str, other: str, **body) -> dict:  # noqa: ANN001
    response = start(client, job_id, other, **body)
    assert response.status_code == 202, response.text
    return wait(client, job_id, response.json()["id"])


def count_tasks(client) -> int:  # noqa: ANN001
    return run_sql(client.app, "SELECT count(*) AS n FROM ai_tasks")[0]["n"]


def test_ai_compare_explains_the_differences(fake_llm):
    with ai_app() as client:
        first, second = add_job(client, INVOICE_V1), add_job(client, INVOICE_V2)
        task = run_compare(client, first, second)
    assert task["status"] == "done", task
    assert task["tool"] == "compare" and task["params"] == {"other": second}
    result = task["result"]
    assert result["overview"].startswith("Fake comparison from the test model server")
    assert 1 <= len(result["differences"]) <= 15
    for difference in result["differences"]:
        assert set(difference) == {"text", "first_pages", "second_pages", "importance"}
        assert difference["importance"] in ("high", "medium", "low")
        assert set(difference["first_pages"]) <= {0} and set(difference["second_pages"]) <= {0}  # zero-based
    texts = " ".join(d["text"] for d in result["differences"])
    assert "RM 74.00" in texts and "Stapler" in texts
    # The model got the list of differences, not the documents: unchanged lines are not sent.
    assert len(fake_llm.chats) == 1
    chat = fake_llm.chats[0]
    assert chat["messages"][0]["content"].startswith("TOOL: compare")
    user = chat["messages"][-1]["content"]
    assert user.index(DOC_START) < user.index("RM 74.00") < user.index(DOC_END) < user.index("TASK:\n")
    assert "INV-2024-001" not in user and "Payment is due within 30 days" not in user
    assert chat["format"]["properties"]["differences"]["items"]["properties"]["importance"]["enum"] == [
        "high", "medium", "low"]


def test_ai_compare_in_malay(fake_llm):
    with ai_app() as client:
        first, second = add_job(client, INVOICE_V1), add_job(client, INVOICE_V2)
        task = run_compare(client, first, second, language="ms")
    assert task["result"]["overview"].startswith("Perbandingan palsu")


def test_ai_compare_needs_consent(fake_llm):
    with ai_app() as client:
        first, second = add_job(client, INVOICE_V1), add_job(client, INVOICE_V2)
        response = start(client, first, second, consent=False)
        assert error_of(response) == (422, "consent_required")
        assert client.get(f"/api/ocr/jobs/{first}/ai").json() == []
    assert fake_llm.chats == []


def test_ai_compare_checks_the_other_document(fake_llm):
    app = create_app(make_settings(llm_enabled=True))
    with UserClient(app) as owner, UserClient(app) as stranger:
        mine = add_job(owner, INVOICE_V1)
        theirs = add_job(stranger, INVOICE_V2)
        queued = add_job(owner, INVOICE_V2, status="queued")
        assert error_of(start(owner, mine, theirs)) == (404, "job_not_found")
        assert error_of(start(owner, mine, "unknown-id")) == (404, "job_not_found")
        assert error_of(start(owner, mine, queued)) == (409, "job_not_done")
        assert error_of(start(owner, mine, mine)) == (422, "same_document")
        assert error_of(start(owner, mine, None)) == (422, "invalid_request")
        assert error_of(start(owner, mine, "a/b")) == (422, "invalid_request")
        assert error_of(start(stranger, mine, theirs)) == (404, "job_not_found")
        assert error_of(start(stranger, theirs, mine)) == (404, "job_not_found")
    assert fake_llm.chats == []


class ScriptedLlm:
    provider = "ollama"
    model = "scripted-model"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list = []

    async def chat(self, messages, *, json_schema=None):  # noqa: ANN001
        self.calls.append((messages, json_schema))
        return self.replies.pop(0)

    async def availability(self):
        return LlmAvailability(True)


def test_ai_compare_cites_only_existing_pages():
    reply = json.dumps({
        "overview": "Two things changed.",
        "differences": [
            {"text": "The total went up.", "first_pages": [1, 3, 0], "second_pages": [2, 99], "importance": "high"},
            {"text": "Bad importance.", "first_pages": [1], "second_pages": [1], "importance": "critical"},
            {"text": "   ", "first_pages": [1], "second_pages": [1], "importance": "low"},
        ] + [{"text": f"Minor {n}", "first_pages": [], "second_pages": [], "importance": "low"} for n in range(20)],
    })
    llm = ScriptedLlm(reply)
    with UserClient(create_app(make_settings(llm_enabled=True), llm_client=llm)) as client:
        first = add_job(client, INVOICE_V1)  # one page
        second = add_job(client, INVOICE_V2 + [[("Text", "Second page")]])  # two pages
        task = run_compare(client, first, second)
    differences = task["result"]["differences"]
    assert differences[0] == {"text": "The total went up.", "first_pages": [0], "second_pages": [1], "importance": "high"}
    assert len(differences) == 15 and all(d["text"] != "Bad importance." for d in differences)


def test_ai_compare_allows_no_differences():
    llm = ScriptedLlm(json.dumps({"overview": "The documents are the same.", "differences": []}))
    with UserClient(create_app(make_settings(llm_enabled=True), llm_client=llm)) as client:
        first, second = add_job(client, INVOICE_V1), add_job(client, INVOICE_V1)
        task = run_compare(client, first, second)
    assert task["status"] == "done" and task["result"]["differences"] == []
    assert "identical" in llm.calls[0][0][-1].content


def test_ai_compare_invalid_reply_is_retried_then_fails():
    llm = ScriptedLlm("not json", json.dumps({"differences": []}))
    with UserClient(create_app(make_settings(llm_enabled=True), llm_client=llm)) as client:
        first, second = add_job(client, INVOICE_V1), add_job(client, INVOICE_V2)
        task = run_compare(client, first, second)
    assert task["status"] == "failed" and task["error_code"] == "assistant_invalid_response"


def test_compact_text_respects_the_limit():
    first = as_job([[("Text", f"Original line {n} with some words") for n in range(400)]])
    second = as_job([[("Text", f"Changed line {n} with other words") for n in range(400)]])
    text, cut = compact_text(compare_jobs(first, second), 2000)
    assert len(text) <= 2000 and cut and text.endswith("(More differences exist but are not shown.)")


def test_ai_compare_task_expires_with_the_earlier_document(fake_llm):
    from app.services.retention import RetentionSweeper

    with ai_app() as client:
        first = add_job(client, INVOICE_V1, expires_at="2999-01-02T00:00:00.000000Z")
        second = add_job(client, INVOICE_V2, expires_at="2999-01-01T00:00:00.000000Z")
        kept = add_job(client, INVOICE_V1, expires_at="2999-01-02T00:00:00.000000Z")
        task = run_compare(client, first, second)
        unrelated = run_compare(client, kept, first)
        assert task["expires_at"] == "2999-01-01T00:00:00.000000Z"
        assert unrelated["expires_at"] == "2999-01-02T00:00:00.000000Z"
        # The other document expires: its text must not outlive it in a task of the first document.
        run_sql(client.app, "UPDATE documents SET body = jsonb_set(body, '{expires_at}', to_jsonb(%s::text)) "
                "WHERE id = %s", ("2000-01-01T00:00:00.000000Z", second))
        app = client.app
        sweeper = RetentionSweeper(app.state.store, app.state.file_store, app.state.settings, app.state.accounts,
                                   app.state.export_files, ai_tasks=app.state.ai_tasks)
        summary = asyncio.run(sweeper.sweep_once())
        assert summary["ai_tasks_deleted"] == 1
        assert client.get(f"/api/ocr/jobs/{first}/ai/{task['id']}").status_code == 404
        assert [t["id"] for t in client.get(f"/api/ocr/jobs/{kept}/ai").json()] == [unrelated["id"]]


@pytest.mark.parametrize("deleted", ["first", "second"])
def test_deleting_either_document_deletes_the_compare_task(deleted, fake_llm):
    with ai_app() as client:
        first, second, third = add_job(client, INVOICE_V1), add_job(client, INVOICE_V2), add_job(client, INVOICE_V1)
        task = run_compare(client, first, second)
        kept = run_compare(client, third, first if deleted == "second" else second)
        assert client.delete(f"/api/ocr/jobs/{first if deleted == 'first' else second}").status_code == 200
        assert count_tasks(client) == 1
        if deleted == "second":
            assert client.get(f"/api/ocr/jobs/{first}/ai/{task['id']}").status_code == 404
        assert client.get(f"/api/ocr/jobs/{third}/ai/{kept['id']}").status_code == 200


def test_deleting_a_batch_deletes_compare_tasks_that_mention_its_documents(fake_llm):
    from .conftest import make_pdf

    with ai_app() as client:
        batch = client.post("/api/ocr/batches", json={"goal": "text_only", "planned_documents": 1}).json()
        done = client.process(files={"document": ("a.pdf", make_pdf(1), "application/pdf")},
                              data={"goal": "text_only", "batch_id": batch["batch_id"]})
        assert done.status_code == 200, done.text
        in_batch = done.json()["job_id"]
        standalone = add_job(client, INVOICE_V1)
        assert run_compare(client, standalone, in_batch)["status"] == "done"
        assert client.delete(f"/api/ocr/batches/{batch['batch_id']}").status_code == 200
        assert count_tasks(client) == 0


def test_other_document_deleted_before_the_task_runs_is_abandoned(fake_llm):
    settings = make_settings(llm_enabled=True, ai_worker_enabled=False)
    with UserClient(create_app(settings)) as client:
        first, second = add_job(client, INVOICE_V1), add_job(client, INVOICE_V2)
        task = start(client, first, second).json()
        # Behind the API's back (the cascade would delete the task): the worker must not run it.
        run_sql(settings, "DELETE FROM documents WHERE id = %s", (second,))
        worker = client.app.state.ai_worker
        claimed = asyncio.run(client.app.state.ai_tasks.claim_next())
        assert claimed["id"] == task["id"]
        assert asyncio.run(worker.run(claimed)) == "abandoned"
    assert fake_llm.chats == []
