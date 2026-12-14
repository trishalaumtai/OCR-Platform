"""JSON (.json): the reviewed result plus what is needed to trust it.

Top level: ``export_version`` (2), a ``schema`` note, ``document`` (uploaded file name), ``goal``,
``exported_at`` (UTC, ISO 8601), ``corrected``, ``corrections`` (audit list: page one-based,
element zero-based index on that page, type, original OCR text, corrected text) and ``result`` (the
OCR result with corrections applied; pages, elements, tables, formulas, pictures, warnings and
quality kept as the service returned them). When key information was extracted, ``fields`` holds
it as reviewed (the user's corrections applied, each item's rule output in ``original_values``).

Never included: the owner or user id, storage paths, the OCR service's job id, or media URLs
(a picture's ``image_url`` is replaced by ``image``, the file name it has in the "images" export).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping

from .common import correction_records, document_name, picture_names, reviewed_result

SCHEMA_NOTE = (
    "OCR Platform export v2. 'result' is the OCR result with the reviewer's corrections applied. "
    "'corrections' lists each change: 'page' is one-based, 'element' is the zero-based position of "
    "the element on that page, 'original' is the OCR text and 'corrected' the reviewed text. "
    "'fields' (only when key information was extracted) lists each field with its reviewed 'values' "
    "and the extracted 'original_values'; there 'page' is zero-based and 'source' is document, ai, "
    "ai_inferred or user. 'fields.form_fields' (labelled lines of a form) and 'fields.checkboxes' "
    "(boxes read from the recognised text; 'checked' is the reviewed state, 'original_checked' as "
    "read; a tick the OCR could not read may be missing) are null when not extracted. "
    "Element boxes ('bbox') are fractions (0..1) of the page, origin top-left. Tables are LaTeX "
    "'tabular' text; formulas are LaTeX. Picture 'description' is generated automatically."
)

# Keys of the result that identify the service or storage, never exported.
_DROP_RESULT_KEYS = {"job_id", "owner", "user_id", "stored_as", "path", "result_job_id"}


def build_json(job: Mapping[str, Any], *, now: datetime | None = None, fields: dict | None = None) -> dict:
    result = reviewed_result(job)
    for key in _DROP_RESULT_KEYS:
        result.pop(key, None)
    names = picture_names(result)
    for page in result.get("pages") or []:
        for index, element in enumerate(page.get("elements") or []):
            if "image_url" in element:
                url = element.pop("image_url")
                element["image"] = names.get((page.get("page_number"), index)) if url else None
    corrections = correction_records(job)
    goal = job.get("goal")
    data = {
        "export_version": 2,
        "schema": SCHEMA_NOTE,
        "document": document_name(job),
        "goal": goal if isinstance(goal, (str, type(None))) else str(goal),
        "exported_at": (now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z"),
        "corrected": bool(corrections),
        "corrections": corrections,
        "result": result,
    }
    if fields is not None:
        data["fields"] = fields
    return data


def write_json(job: Mapping[str, Any], out, fields: dict | None = None) -> None:
    out.write((json.dumps(build_json(job, fields=fields), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
