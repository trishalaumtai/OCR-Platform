"""Key information (``job["fields"]`` with the user's ``field_corrections``) as rows for the exports.

``reviewed_fields`` (services/fields) gives the reviewed view; this module turns it into the rows
every format shows: one row per value (a field with no value: one row, empty value, source "Not
found"), pages one-based, labels and sources in the export's language. When a job has no key
information (``fields_of`` returns None) the exports behave exactly as they did without it.

Form fields and checkboxes (Priority 2 §B2): ``form_rows``/``checkbox_rows`` for the tables of each
format, and ``form_lines``/``checkbox_lines`` as plain "Label: value" / "Group: ☒ Label" lines (used
by the LaTeX and knowledge-base exports). Their labels are in ``FORM_LABELS`` (English and Malay).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ..fields import CATEGORY_LABELS, LINE_ITEM_COLUMNS, LINE_ITEM_LABELS, field_label, reviewed_fields
from .common import Labels, clean_text

_SOURCES = {"document", "ai", "ai_inferred", "user"}


def fields_of(job: Mapping[str, Any]) -> dict | None:
    """The reviewed key information, or None when none was extracted (or it is unusable)."""
    try:
        fields = reviewed_fields(job)
    except Exception:  # noqa: BLE001 - malformed stored fields never break the other exports
        return None
    return fields if isinstance(fields, dict) else None


def has_line_items(fields: Mapping[str, Any] | None) -> bool:
    line_items = (fields or {}).get("line_items")
    return isinstance(line_items, Mapping) and bool(line_items.get("rows"))


def category_label(fields: Mapping[str, Any], t: Labels) -> str:
    category = fields.get("category")
    labels = CATEGORY_LABELS.get(category) if isinstance(category, str) else None
    return labels[t.lang] if labels else clean_text(category or "")


def source_label(source: Any, t: Labels) -> str:
    return t(f"source_{source}") if source in _SOURCES else t("source_document")


def _page(value: Any) -> int | None:
    return value + 1 if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


@dataclass
class KeyRow:
    key: str
    field: str
    value: str
    normalised: str
    source: str
    page: int | None  # one-based
    evidence: str
    kind: str
    found: bool


def key_rows(fields: Mapping[str, Any], t: Labels) -> list[KeyRow]:
    rows: list[KeyRow] = []
    for item in fields.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        key = str(item.get("key") or "")
        label = clean_text(field_label(key, t.lang, item.get("label") if key.startswith("custom:") else None))
        kind = str(item.get("kind") or "text")
        values = [v for v in item.get("values") or [] if isinstance(v, Mapping)]
        if not values:
            rows.append(KeyRow(key, label, "", "", t("source_missing"), None, "", kind, False))
            continue
        for value in values:
            rows.append(
                KeyRow(
                    key=key,
                    field=label,
                    value=clean_text(value.get("value")),
                    normalised=clean_text(value.get("normalized")),
                    source=source_label(value.get("source"), t),
                    page=_page(value.get("page")),
                    evidence=clean_text(value.get("evidence")),
                    kind=kind,
                    found=True,
                )
            )
    return rows


def key_headers(t: Labels) -> list[str]:
    return [t("col_field"), t("col_value"), t("col_normalised"), t("col_source"), t("col_page"), t("col_evidence")]


def line_item_headers(t: Labels) -> list[str]:
    return [LINE_ITEM_LABELS[c][t.lang] for c in LINE_ITEM_COLUMNS] + [t("col_page"), t("col_table")]


def line_item_rows(fields: Mapping[str, Any]) -> list[list[Any]]:
    """[description, quantity, unit_price, amount (text), page (one-based or None), table (or None)]."""
    rows = []
    for row in ((fields.get("line_items") or {}).get("rows") or []):
        if not isinstance(row, Mapping):
            continue
        table = row.get("table")
        rows.append(
            [clean_text(row.get(c)) for c in LINE_ITEM_COLUMNS]
            + [_page(row.get("page")), table if isinstance(table, int) and not isinstance(table, bool) else None]
        )
    return rows


# ── Form fields and checkboxes (Priority 2 contract §B2) ─────────────────────

FORM_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "form_fields": "Form fields",
        "checkboxes": "Checkboxes",
        "col_label": "Label",
        "col_group": "Group",
        "col_ticked": "Ticked",
        "col_state": "State",
        "col_corrected": "Corrected",
        "yes": "Yes",
        "no": "No",
        "ticked": "Ticked",
        "not_ticked": "Not ticked",
        "checkbox_note": "Read from the recognised text. A tick the OCR could not read may be missing.",
    },
    "ms": {
        "form_fields": "Medan borang",
        "checkboxes": "Kotak semak",
        "col_label": "Label",
        "col_group": "Kumpulan",
        "col_ticked": "Ditanda",
        "col_state": "Keadaan",
        "col_corrected": "Diperbetulkan",
        "yes": "Ya",
        "no": "Tidak",
        "ticked": "Ditanda",
        "not_ticked": "Tidak ditanda",
        "checkbox_note": "Dibaca daripada teks yang dikenal pasti. Tanda yang tidak dapat dibaca oleh OCR mungkin "
        "tiada.",
    },
}

CHECKED_GLYPH = "☒"
UNCHECKED_GLYPH = "☐"


def _language(labels: Any) -> str:
    """"en" or "ms" from a ``Labels``, a language code or anything else (English)."""
    lang = getattr(labels, "lang", labels)
    return lang if lang in FORM_LABELS else "en"


def form_label(labels: Any, key: str) -> str:
    return FORM_LABELS[_language(labels)][key]


def has_form_fields(fields: Mapping[str, Any] | None) -> bool:
    return isinstance((fields or {}).get("form_fields"), list) and bool(form_rows(fields or {}))


def has_checkboxes(fields: Mapping[str, Any] | None) -> bool:
    return isinstance((fields or {}).get("checkboxes"), list) and bool(checkbox_rows(fields or {}))


def key_information_is_zip(fields: Mapping[str, Any] | None) -> bool:
    """The csv export of the key information is a ZIP (more than one CSV) rather than one CSV."""
    return has_line_items(fields) or has_form_fields(fields) or has_checkboxes(fields)


@dataclass
class FormRow:
    label: str
    value: str
    page: int | None  # one-based
    evidence: str


@dataclass
class CheckboxRow:
    group: str
    label: str
    checked: bool
    page: int | None  # one-based
    corrected: bool
    evidence: str


def form_rows(fields: Mapping[str, Any]) -> list[FormRow]:
    rows: list[FormRow] = []
    for entry in fields.get("form_fields") or []:
        if not isinstance(entry, Mapping):
            continue
        label, value = clean_text(entry.get("label")), clean_text(entry.get("value"))
        if label or value:
            rows.append(FormRow(label, value, _page(entry.get("page")), clean_text(entry.get("evidence"))))
    return rows


def checkbox_rows(fields: Mapping[str, Any]) -> list[CheckboxRow]:
    rows: list[CheckboxRow] = []
    for box in fields.get("checkboxes") or []:
        if not isinstance(box, Mapping):
            continue
        label = clean_text(box.get("label"))
        if not label:
            continue
        rows.append(
            CheckboxRow(
                group=clean_text(box.get("group")),
                label=label,
                checked=box.get("checked") is True,
                page=_page(box.get("page")),
                corrected=box.get("corrected") is True,
                evidence=clean_text(box.get("evidence")),
            )
        )
    return rows


def form_headers(labels: Any) -> list[str]:
    """Label, Value, Page, Evidence."""
    t = FORM_LABELS[_language(labels)]
    common = Labels(_language(labels))
    return [t["col_label"], common("col_value"), common("col_page"), common("col_evidence")]


def checkbox_headers(labels: Any, *, state: bool = False) -> list[str]:
    """Group, Label, Ticked (or State), Page, Corrected."""
    t = FORM_LABELS[_language(labels)]
    common = Labels(_language(labels))
    return [t["col_group"], t["col_label"], t["col_state" if state else "col_ticked"], common("col_page"),
            t["col_corrected"]]


def yes_no(value: bool, labels: Any) -> str:
    return form_label(labels, "yes" if value else "no")


def tick_state(value: bool, labels: Any) -> str:
    """"Ticked" / "Not ticked": the state as words, never only as a glyph."""
    return form_label(labels, "ticked" if value else "not_ticked")


def form_lines(fields: Mapping[str, Any] | None, labels: Any = "en") -> list[str]:
    """Each form field as one "Label: value" line (line breaks in a value become spaces)."""
    if not fields:
        return []
    return [f"{' '.join(row.label.split())}: {' '.join(row.value.split())}" for row in form_rows(fields)]


def checkbox_lines(fields: Mapping[str, Any] | None, labels: Any = "en") -> list[str]:
    """Each checkbox as one line: "☒ Label" (ticked) or "☐ Label", prefixed with "Group: " when the
    box has a group. The glyph is the reviewed state (the user's correction when there is one)."""
    if not fields:
        return []
    lines = []
    for row in checkbox_rows(fields):
        glyph = CHECKED_GLYPH if row.checked else UNCHECKED_GLYPH
        text = f"{glyph} {' '.join(row.label.split())}"
        lines.append(f"{' '.join(row.group.split())}: {text}" if row.group else text)
    return lines
