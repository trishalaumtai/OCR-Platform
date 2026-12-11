"""Key information (``job["fields"]`` with the user's ``field_corrections``) as rows for the exports.

``reviewed_fields`` (services/fields) gives the reviewed view; this module turns it into the rows
every format shows: one row per value (a field with no value: one row, empty value, source "Not
found"), pages one-based, labels and sources in the export's language. When a job has no key
information (``fields_of`` returns None) the exports behave exactly as they did without it.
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
