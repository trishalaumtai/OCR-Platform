"""Glue between the "Extract key information" rules (``services/fields``) and the job lifecycle.

- ``field_request``: checks what an upload, a batch or the extract endpoint asks for (422 otherwise).
- ``fields_on_completion``: when a ``key_information`` job finishes, the rules run (in a worker
  thread) on its result and the key information is stored in the same write as the result. A
  problem here never fails the OCR job: the job is stored without ``fields`` (the user can run
  "Extract again"), and only the exception class is logged, never document content or values.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Mapping

from ..errors import PlatformError
from .fields import CATEGORIES, DEFAULT_CATEGORY, clean_custom_fields
from .fields.rules import extract_fields

log = logging.getLogger(__name__)

KEY_INFORMATION_GOAL = "key_information"


def field_request(category: str | None, custom_fields: list[str] | None) -> dict:
    """``{"category", "custom_fields"}`` with the custom field names cleaned, or 422 invalid_request."""
    category = category or DEFAULT_CATEGORY
    if category not in CATEGORIES:
        raise PlatformError(
            422, "invalid_request", "Unknown document type for key information.",
            details={"allowed": list(CATEGORIES)},
        )
    try:
        custom = clean_custom_fields(custom_fields)
    except ValueError as error:
        raise PlatformError(422, "invalid_request", str(error)) from None
    return {"category": category, "custom_fields": custom}


def _request_of(job: Mapping[str, Any]) -> dict:
    request = job.get("field_request")
    if not isinstance(request, Mapping):
        return {"category": DEFAULT_CATEGORY, "custom_fields": []}
    category = request.get("category") if request.get("category") in CATEGORIES else DEFAULT_CATEGORY
    custom = request.get("custom_fields") if isinstance(request.get("custom_fields"), list) else []
    return {"category": category, "custom_fields": custom}


async def run_rules(job: Mapping[str, Any], category: str, custom_fields: list[str]) -> dict:
    """The rules, off the event loop."""
    return await asyncio.to_thread(extract_fields, job, category, custom_fields)


async def fields_on_completion(stored: Mapping[str, Any], result: dict) -> dict:
    """Extra top-level fields to store with a finished job's result: ``{"fields": ...}`` for a
    key_information job, else ``{}``. Never raises (except cancellation)."""
    if stored.get("goal") != KEY_INFORMATION_GOAL:
        return {}
    try:
        request = _request_of(stored)
        # A new result: the text corrections of an earlier one do not apply to it.
        job = {"result": result, "corrections": {}}
        fields = await run_rules(job, request["category"], request["custom_fields"])
        return {"fields": fields}
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 (the OCR result is stored whatever happens here)
        log.warning(
            "key information extraction failed",
            extra={"job_id": stored.get("id"), "error": type(error).__name__},
        )
        return {}
