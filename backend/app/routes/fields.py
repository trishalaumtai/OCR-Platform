"""Key information of a finished document ("Extract key information"; Priority 1 contract §1.4).

    POST /api/ocr/jobs/{job_id}/fields/extract       run the rules again (any goal) -> ReviewedFields
    PUT  /api/ocr/jobs/{job_id}/fields/corrections   replace the user's field corrections -> ReviewedFields

``GET /api/ocr/jobs/{job_id}`` returns the same ReviewedFields as ``fields``. Every route needs a
signed-in user and only sees that user's documents (anything else answers 404 job_not_found). The
OCR result is never changed: the rule output (``fields``) and the user's edits (``field_corrections``)
are stored beside it in the job and deleted with it. Nothing here logs field values.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path

from ..config import Settings
from ..dependencies import get_accounts, get_settings, get_store, get_user
from ..errors import PlatformError
from ..schemas.platform import (
    FieldCorrection,
    FieldCorrectionsRequest,
    FieldExtractRequest,
    LineItemsCorrection,
    ReviewedFields,
)
from ..services.document_processing import JOB_GONE
from ..services.fields import kept_corrections, reviewed_fields
from ..services.identity import owner_of
from ..services.key_information import field_request, run_rules
from ..services.limits import admit_export_download
from ..storage.accounts import AccountStore
from ..storage.documents import DocumentStore

router = APIRouter(prefix="/ocr", tags=["key information"])

JOB_ID = r"^[A-Za-z0-9_-]{1,100}$"
NOT_DONE = "This document has not finished processing yet."
NOT_EXTRACTED = "Key information has not been extracted from this document yet."


def _job_gone() -> PlatformError:
    return PlatformError(404, "job_not_found", JOB_GONE)


@router.post(
    "/jobs/{job_id}/fields/extract",
    response_model=ReviewedFields,
    responses={
        404: {"description": "Unknown, expired or deleted job, or not this user's (job_not_found)"},
        409: {"description": "The document has not finished processing (job_not_done)"},
        422: {"description": "Unknown category or invalid custom fields (invalid_request)"},
        429: {"description": "rate_limited (EXPORT_RATE_LIMIT_PER_MINUTE), with Retry-After"},
    },
    summary="Find key information in a finished document",
)
async def extract(
    body: FieldExtractRequest,
    job_id: str = Path(pattern=JOB_ID),
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    accounts: AccountStore = Depends(get_accounts),
    user: dict = Depends(get_user),
) -> ReviewedFields:
    """Runs the extraction rules on the document's text (with the user's text corrections) for any
    goal. Replaces the key information and the request; keeps the field corrections whose field
    is still extracted."""
    await admit_export_download(user, accounts, settings)
    owner = owner_of(user)
    wanted = field_request(body.category, body.custom_fields)
    job = await store.get_job(job_id, owner=owner)
    if job is None:
        raise _job_gone()
    if job.get("status") != "done" or not job.get("result"):
        raise PlatformError(409, "job_not_done", NOT_DONE)
    fields = await run_rules(job, wanted["category"], wanted["custom_fields"])
    previous = job.get("fields") if isinstance(job.get("fields"), dict) else None
    kept = kept_corrections(job.get("field_corrections"), fields, previous)
    changes = {"fields": fields, "field_request": wanted, "field_corrections": kept}
    if not await store.save_fields(job_id, owner=owner, changes=changes):
        raise _job_gone()
    return ReviewedFields.model_validate(reviewed_fields({**job, **changes}))


@router.put(
    "/jobs/{job_id}/fields/corrections",
    response_model=ReviewedFields,
    responses={
        404: {"description": "Unknown, expired or deleted job, or not this user's (job_not_found)"},
        409: {"description": "No key information was extracted from this document (fields_not_extracted)"},
        422: {"description": "Unknown field key or invalid values (invalid_request)"},
    },
    summary="Save the user's corrections of the key information",
)
async def save_corrections(
    body: FieldCorrectionsRequest,
    job_id: str = Path(pattern=JOB_ID),
    store: DocumentStore = Depends(get_store),
    user: dict = Depends(get_user),
) -> ReviewedFields:
    """Replaces the whole map of field corrections (``{key: {"values": [...]}}``, plus
    ``line_items: {"rows": [...]}`` and ``checkboxes: {"c1": {"checked": bool}}``). ``values: []``
    means "not in the document". The rule output is kept unchanged beside it, so any field can be
    reset to what was found. Form fields are read-only (fix the text, then extract again)."""
    owner = owner_of(user)
    job = await store.get_job(job_id, owner=owner)
    if job is None:
        raise _job_gone()
    fields = job.get("fields")
    if job.get("status") != "done" or not isinstance(fields, dict):
        raise PlatformError(409, "fields_not_extracted", NOT_EXTRACTED)
    items = {item.get("key"): item for item in fields.get("items") or [] if isinstance(item, dict)}
    corrections: dict = {}
    for key, correction in body.corrections.items():
        if key == "checkboxes":
            boxes = fields.get("checkboxes")
            ids = {box.get("id") for box in boxes if isinstance(box, dict)} if isinstance(boxes, list) else set()
            if not isinstance(correction, dict) or not set(correction) <= ids:
                raise _invalid("A correction names a checkbox this document does not have.")
            if correction:
                corrections[key] = {box_id: {"checked": tick.checked} for box_id, tick in correction.items()}
            continue
        if key == "line_items":
            if fields.get("line_items") is None or not isinstance(correction, LineItemsCorrection):
                raise _invalid("These line items cannot be corrected.")
            corrections[key] = {"rows": [row.model_dump(mode="json") for row in correction.rows]}
            continue
        item = items.get(key)
        if item is None or not isinstance(correction, FieldCorrection):
            raise _invalid("A correction names a field this document does not have.")
        if not item.get("multiple") and len(correction.values) > 1:
            raise _invalid("This field takes one value.")
        corrections[key] = {"values": [value.model_dump(mode="json") for value in correction.values]}
    if not await store.save_field_corrections(job_id, owner=owner, corrections=corrections):
        raise _job_gone()
    return ReviewedFields.model_validate(reviewed_fields({**job, "field_corrections": corrections}))


def _invalid(message: str) -> PlatformError:
    return PlatformError(422, "invalid_request", message)
