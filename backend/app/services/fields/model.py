"""Key information as stored with a job, and the reviewed view of it (the user's corrections on top).

``job["fields"]`` is what the extraction rules found and is never edited. ``job["field_corrections"]``
holds the user's edits (including AI suggestions the user accepted). ``reviewed_fields`` combines the
two for the API and the exports, keeping the original values beside the reviewed ones.
See the Priority 1 contract (§1.2) for the shapes.
"""
from __future__ import annotations

import copy
from typing import Any, Mapping

SOURCES = ("document", "ai", "ai_inferred", "user")
CORRECTION_SOURCES = ("user", "ai", "ai_inferred")
MAX_VALUES = 50
MAX_VALUE_CHARS = 500
MAX_EVIDENCE_CHARS = 300


def reviewed_fields(job: Mapping[str, Any]) -> dict | None:
    """The job's key information with corrections applied, or None when it was never extracted.

    Never changes ``job``. Each item gains ``corrected`` and ``original_values`` (the rule output);
    ``status`` is recomputed from the reviewed values. Corrections for keys that are no longer
    extracted are ignored.
    """
    fields = job.get("fields")
    if not isinstance(fields, Mapping):
        return None
    corrections = job.get("field_corrections")
    corrections = corrections if isinstance(corrections, Mapping) else {}

    out = {key: copy.deepcopy(value) for key, value in fields.items() if key not in ("items", "line_items")}
    items: list[dict] = []
    for item in fields.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        reviewed = copy.deepcopy(dict(item))
        original = list(reviewed.get("values") or [])
        reviewed["original_values"] = original
        correction = corrections.get(reviewed.get("key"))
        if isinstance(correction, Mapping) and isinstance(correction.get("values"), list):
            reviewed["values"] = copy.deepcopy(correction["values"])
            reviewed["corrected"] = True
        else:
            reviewed["values"] = copy.deepcopy(original)
            reviewed["corrected"] = False
        reviewed["status"] = "found" if reviewed["values"] else "missing"
        items.append(reviewed)
    out["items"] = items

    line_items = fields.get("line_items")
    if isinstance(line_items, Mapping):
        reviewed_items = copy.deepcopy(dict(line_items))
        correction = corrections.get("line_items")
        if isinstance(correction, Mapping) and isinstance(correction.get("rows"), list):
            reviewed_items["rows"] = copy.deepcopy(correction["rows"])
            reviewed_items["corrected"] = True
        else:
            reviewed_items["corrected"] = False
        out["line_items"] = reviewed_items
    else:
        out["line_items"] = None
    return out


def kept_corrections(corrections: Mapping[str, Any] | None, fields: Mapping[str, Any]) -> dict:
    """The corrections that still apply after the fields were extracted again (same keys only)."""
    if not corrections:
        return {}
    keys = {item.get("key") for item in fields.get("items") or [] if isinstance(item, Mapping)}
    if fields.get("line_items") is not None:
        keys.add("line_items")
    return {key: copy.deepcopy(value) for key, value in corrections.items() if key in keys}
