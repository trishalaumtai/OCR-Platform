"""A fake OCR service (test-only) implementing the endpoints ``LiveOcrClient`` calls.

    POST /ocr                   multipart ``document`` + query options -> 200 OcrResult, or 202 job handle
    GET  /ocr/jobs/{job_id}     the job's status (queued -> running -> done), with the result when done
    GET  /media/{job_id}/{name} a picture crop (PNG) of a result returned earlier
    GET  /health                {"status": "ok"} (no key needed, like the real service)

With an ``api_key`` every endpoint except /health needs ``Authorization: Bearer <key>`` (else 401).

What comes back is chosen by a keyword in the uploaded file name (``scenario_for_filename``), e.g.
``invoice-table.pdf`` -> the table result, ``keyinfo-invoice.pdf`` -> an invoice with line items,
``x-failure.png`` -> HTTP 502, ``long_document.pdf`` -> a
202 background job that is done ``job_seconds`` later. Anything else gets the standard result. The
results are the JSON fixtures in ``fixtures/``, each a complete, contract-valid ``OcrResult``; the
fake gives every request a fresh ``job_id`` and the uploaded ``document_name``, as the service does.
"""

from __future__ import annotations

import asyncio
import copy
import json
import struct
import time
import uuid
import zlib
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import JSONResponse, Response

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

# scenario -> fixture file
SCENARIOS: dict[str, str] = {
    "standard": "standard_text.json",
    "multi_page": "multi_page.json",
    "table": "table.json",
    "formula": "formula.json",
    "pictures": "pictures.json",
    "quality_warnings": "quality_warnings.json",
    "empty": "empty.json",
    "failure": "failure.json",
    "long_document": "long_document.json",
    # Key information (synthetic: made-up businesses and people only).
    "invoice": "invoice.json",
    "receipt": "receipt.json",
    "application_form": "application_form.json",
    # Checkbox glyphs as the live OCR model returns them (one ticked box came back as a Picture).
    "checkbox_form": "checkbox_form.json",
    "injection": "injection.json",  # normal text plus a line that tries to instruct the AI model
    # A made-up statement whose "Total equity" repeats the figure above it (finding 1.2).
    "statement": "statement.json",
}
SUCCESS_SCENARIOS = [name for name in SCENARIOS if name != "failure"]

# File-name keyword -> scenario. First match wins; the name is lower-cased and "-"/" " become "_".
KEYWORDS: list[tuple[str, str]] = [
    ("long_document", "long_document"),
    ("multi_page", "multi_page"),
    ("quality", "quality_warnings"),
    ("picture", "pictures"),
    ("formula", "formula"),
    ("table", "table"),
    ("empty", "empty"),
    ("fail", "failure"),
    # After the older keywords, so "invoice-table.pdf" still picks the table result.
    ("injection", "injection"),
    ("receipt", "receipt"),
    ("checkbox_form", "checkbox_form"),
    ("application_form", "application_form"),
    ("invoice", "invoice"),
    ("statement", "statement"),
]

MAX_JOBS = 200  # like the service's in-memory job store, oldest dropped first


def scenario_for_filename(filename: str | None) -> str:
    name = (filename or "").lower().replace("-", "_").replace(" ", "_")
    for keyword, scenario in KEYWORDS:
        if keyword in name:
            return scenario
    return "standard"


@lru_cache(maxsize=None)
def _fixture_text(filename: str) -> str:
    return (FIXTURES_DIR / filename).read_text(encoding="utf-8")


def load_fixture_json(scenario: str) -> dict:
    """A fresh copy of a scenario's fixture, exactly as stored."""
    return json.loads(_fixture_text(SCENARIOS[scenario]))


def apply_picture_options(result: dict, *, describe_pictures: bool, include_crops: bool) -> dict:
    """What the real service does with the picture options: without ``describe_pictures`` no
    descriptions (and no caption warnings); without ``include_crops`` no ``image_url``."""
    for page in result.get("pages", []):
        for element in page.get("elements", []):
            if element.get("type") != "Picture":
                continue
            if not describe_pictures:
                element["description"] = ""
            if not include_crops:
                element["image_url"] = None
    if not describe_pictures:
        result["warnings"] = [w for w in result.get("warnings", []) if "picture caption" not in w]
    return result


def build_result(scenario: str, *, job_id: str, document_name: str, describe_pictures: bool, include_crops: bool) -> dict:
    """The result the fake returns for one request: the fixture with this job's id and name."""
    result = load_fixture_json(scenario)
    old_id = result["job_id"]
    result["job_id"] = job_id
    result["document_name"] = document_name
    for page in result.get("pages", []):
        for element in page.get("elements", []):
            if element.get("image_url"):
                element["image_url"] = element["image_url"].replace(f"/media/{old_id}/", f"/media/{job_id}/")
    return apply_picture_options(result, describe_pictures=describe_pictures, include_crops=include_crops)


@lru_cache(maxsize=4)
def picture_png(width: int = 240, height: int = 160) -> bytes:
    """A small generated PNG (diagonal stripes) served for every picture crop."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows += bytes((220, 230, 245) if ((x + y) // 12) % 2 == 0 else (190, 205, 230))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b"")


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).isoformat()


@dataclass
class FakeJob:
    job_id: str
    created: float  # by the fake's clock
    created_at: str
    result: dict


@dataclass
class ReceivedDocument:
    """One POST /ocr the fake received (tests inspect these)."""

    filename: str
    content_type: str | None
    size_bytes: int
    params: dict[str, str]
    authorization: str | None
    scenario: str
    job_id: str | None = None


@dataclass
class FakeOcrService:
    """The fake service's state and its FastAPI app (``.app``).

    ``clock`` (monotonic seconds) decides how far a background job has got; tests may replace it.
    ``delay_seconds`` is waited before answering ``POST /ocr`` (so loading states are visible).
    """

    api_key: str | None = None
    delay_seconds: float = 0.0
    job_seconds: float = 4.0
    clock: Callable[[], float] = time.monotonic
    received: list[ReceivedDocument] = field(default_factory=list)
    results: dict[str, dict] = field(default_factory=dict)  # job_id -> result returned
    jobs: OrderedDict[str, FakeJob] = field(default_factory=OrderedDict)
    media_requests: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.app = self._build_app()

    # ── helpers ──────────────────────────────────────────────────────────────

    def _unauthorized(self, request: Request) -> JSONResponse | None:
        if not self.api_key:
            return None
        if request.headers.get("authorization") != f"Bearer {self.api_key}":
            return JSONResponse(status_code=401, content={"detail": "Invalid or missing API key"})
        return None

    def _job_status(self, job: FakeJob) -> dict:
        elapsed = self.clock() - job.created
        if elapsed < self.job_seconds / 4:
            status = "queued"
        elif elapsed < self.job_seconds:
            status = "running"
        else:
            status = "done"
        return {
            "job_id": job.job_id,
            "kind": "single",
            "status": status,
            "created_at": job.created_at,
            "updated_at": _iso(time.time()),
            "result": job.result if status == "done" else None,
            "error": None,
        }

    # ── the HTTP API ─────────────────────────────────────────────────────────

    def _build_app(self) -> FastAPI:
        app = FastAPI(title="Fake OCR service (tests only)")

        @app.get("/health")
        async def health() -> dict:
            return {"status": "ok"}

        @app.post("/ocr")
        async def ocr(request: Request, document: UploadFile | None = File(None)) -> Response:
            if denied := self._unauthorized(request):
                return denied
            if document is None:
                return JSONResponse(status_code=422, content={"detail": "field 'document' is required"})
            content = await document.read()
            params = dict(request.query_params)
            scenario = scenario_for_filename(document.filename)
            received = ReceivedDocument(
                filename=document.filename or "",
                content_type=document.content_type,
                size_bytes=len(content),
                params=params,
                authorization=request.headers.get("authorization"),
                scenario=scenario,
            )
            self.received.append(received)
            if self.delay_seconds:
                await asyncio.sleep(self.delay_seconds)

            if scenario == "failure":
                failure = load_fixture_json("failure")
                return JSONResponse(status_code=failure["status_code"], content=failure["body"])

            job_id = f"fake-{scenario.replace('_', '')}-{uuid.uuid4().hex[:12]}"
            received.job_id = job_id
            result = build_result(
                scenario,
                job_id=job_id,
                document_name=document.filename or "document",
                describe_pictures=params.get("describe_pictures", "false") == "true",
                include_crops=params.get("include_crops", "true") == "true",
            )
            self.results[job_id] = result
            if scenario == "long_document":
                self.jobs[job_id] = FakeJob(job_id, self.clock(), _iso(time.time()), result)
                while len(self.jobs) > MAX_JOBS:
                    self.jobs.popitem(last=False)
                return JSONResponse(
                    status_code=202,
                    content={"job_id": job_id, "status": "queued", "result_url": f"/ocr/jobs/{job_id}"},
                )
            return JSONResponse(status_code=200, content=result)

        @app.get("/ocr/jobs/{job_id}")
        async def job(job_id: str, request: Request) -> Response:
            if denied := self._unauthorized(request):
                return denied
            found = self.jobs.get(job_id)
            if found is None:
                return JSONResponse(status_code=404, content={"detail": "Job not found"})
            return JSONResponse(status_code=200, content=self._job_status(found))

        @app.get("/media/{job_id}/{filename}")
        async def media(job_id: str, filename: str, request: Request) -> Response:
            if denied := self._unauthorized(request):
                return denied
            self.media_requests.append(f"/media/{job_id}/{filename}")
            result = self.results.get(job_id)
            wanted = f"/media/{job_id}/{filename}"
            known = result is not None and any(
                element.get("image_url") == wanted
                for page in result.get("pages", [])
                for element in page.get("elements", [])
            )
            if not known:
                return JSONResponse(status_code=404, content={"detail": "Not found"})
            return Response(content=picture_png(), media_type="image/png")

        return app

    @property
    def calls(self) -> int:
        """How many documents were sent to the service."""
        return len(self.received)

    def expected_result(self, job_id: str) -> dict:
        """A deep copy of the result the fake returned for ``job_id``."""
        return copy.deepcopy(self.results[job_id])
