"""Comparing two of the user's finished documents (Priority 2 contract §C1).

    POST /api/ocr/compare   {"first": job_id, "second": job_id}  ->  200 Comparison

The comparison is computed on demand from both documents' reviewed text (the user's corrections
applied) by ``services/compare.py`` in a worker thread, and never stored. Both documents must be
the signed-in user's (else 404 ``job_not_found``, without saying which or why) and finished (409
``job_not_done``). Requests share the per-user single-download rate limit
(EXPORT_RATE_LIMIT_PER_MINUTE). Logs carry codes only, never document text or names.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..dependencies import get_accounts, get_settings, get_store, get_user
from ..errors import PlatformError
from ..services.compare import compare_jobs
from ..services.document_processing import JOB_GONE
from ..services.identity import owner_of
from ..services.limits import admit_export_download
from ..storage.accounts import AccountStore
from ..storage.documents import DocumentStore

router = APIRouter(prefix="/ocr", tags=["compare"])

ID = r"^[A-Za-z0-9_-]{1,100}$"


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first: str = Field(pattern=ID)
    second: str = Field(pattern=ID)


def same_document() -> PlatformError:
    return PlatformError(422, "same_document", "Choose two different documents to compare.")


async def finished_job(store: DocumentStore, job_id: str, owner: str) -> dict:
    """The owner's finished job, else 404 job_not_found / 409 job_not_done."""
    job = await store.get_job(job_id, owner=owner)
    if job is None:
        raise PlatformError(404, "job_not_found", JOB_GONE)
    if job.get("status") != "done" or not job.get("result"):
        raise PlatformError(409, "job_not_done", "This document has not finished processing yet.")
    return job


@router.post(
    "/compare",
    responses={
        200: {"description": "The Comparison (see services/compare.py and docs/API_INTEGRATION.md)"},
        404: {"description": "job_not_found: either document is unknown, expired, deleted or not this user's"},
        409: {"description": "job_not_done: either document has not finished processing"},
        422: {"description": "same_document (the same id twice) or invalid_request"},
        429: {"description": "rate_limited (shares EXPORT_RATE_LIMIT_PER_MINUTE), with Retry-After"},
    },
    summary="Compare two finished documents",
)
async def compare(
    body: CompareRequest,
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    accounts: AccountStore = Depends(get_accounts),
    user: dict = Depends(get_user),
) -> dict[str, Any]:
    """What changed from ``first`` to ``second``: a line diff with word-level detail, changed
    numbers and dates, structure (pages, headings, tables, pictures, formulas) and key information.
    Computed now, never stored; ``truncated`` is true when a size limit cut the comparison."""
    if body.first == body.second:
        raise same_document()
    await admit_export_download(user, accounts, settings)
    owner = owner_of(user)
    first = await finished_job(store, body.first, owner)
    second = await finished_job(store, body.second, owner)
    return await asyncio.to_thread(compare_jobs, first, second)
