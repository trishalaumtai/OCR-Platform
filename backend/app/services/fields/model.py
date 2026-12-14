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

    out = {
        key: copy.deepcopy(value)
        for key, value in fields.items()
        if key not in ("items", "line_items", "form_fields", "checkboxes")
    }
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

    # Priority 2: form fields (read-only) and checkboxes (ticks can be corrected). Older stored
    # fields have neither key: they read as null.
    form_fields = fields.get("form_fields")
    out["form_fields"] = (
        [copy.deepcopy(dict(f)) for f in form_fields if isinstance(f, Mapping)] if isinstance(form_fields, list) else None
    )
    out["checkboxes"] = _reviewed_checkboxes(fields.get("checkboxes"), corrections.get("checkboxes"))
    return out


def _reviewed_checkboxes(boxes: Any, correction: Any) -> list[dict] | None:
    """Each box with the user's tick applied: ``checked`` (reviewed), ``original_checked`` (as read)
    and ``corrected``. A correction for an id the boxes do not have is ignored."""
    if not isinstance(boxes, list):
        return None
    ticks = correction if isinstance(correction, Mapping) else {}
    out: list[dict] = []
    for box in boxes:
        if not isinstance(box, Mapping):
            continue
        reviewed = copy.deepcopy(dict(box))
        original = bool(reviewed.get("checked"))
        tick = ticks.get(reviewed.get("id"))
        wanted = tick.get("checked") if isinstance(tick, Mapping) else None
        reviewed["original_checked"] = original
        if isinstance(wanted, bool):
            reviewed["checked"] = wanted
            reviewed["corrected"] = True
        else:
            reviewed["checked"] = original
            reviewed["corrected"] = False
        out.append(reviewed)
    return out


def _box_place(box: Mapping[str, Any]) -> tuple:
    return (box.get("label"), box.get("group"), box.get("page"), box.get("element"))


def kept_corrections(
    corrections: Mapping[str, Any] | None, fields: Mapping[str, Any], previous: Mapping[str, Any] | None = None
) -> dict:
    """The corrections that still apply after the fields were extracted again (same keys only).

    Checkbox ticks are kept per box id, only when the new extraction has a box with that id and,
    when the ``previous`` fields are given, it is the same box (label, group, page and element):
    ids are numbered in reading order, so after a text correction an id can name another box."""
    if not corrections:
        return {}
    keys = {item.get("key") for item in fields.get("items") or [] if isinstance(item, Mapping)}
    if fields.get("line_items") is not None:
        keys.add("line_items")
    kept = {key: copy.deepcopy(value) for key, value in corrections.items() if key in keys}
    ticks = corrections.get("checkboxes")
    if isinstance(ticks, Mapping) and isinstance(fields.get("checkboxes"), list):
        new = {b.get("id"): _box_place(b) for b in fields["checkboxes"] if isinstance(b, Mapping)}
        old_boxes = (previous or {}).get("checkboxes")
        old = {b.get("id"): _box_place(b) for b in old_boxes if isinstance(b, Mapping)} if isinstance(
            old_boxes, list) else None
        boxes = {
            box_id: copy.deepcopy(tick)
            for box_id, tick in ticks.items()
            if box_id in new and (old is None or old.get(box_id) == new[box_id])
        }
        if boxes:
            kept["checkboxes"] = boxes
    return kept
