"""Plain text (.txt): UTF-8, pages in order, elements in reading order, blocks separated by a
blank line. Tables become tab-separated rows (merged cells keep their text in the first cell);
formulas their readable Unicode form. Pictures contribute nothing (they have no document text)."""

from __future__ import annotations

from typing import Any, Mapping

from .common import element_text, formula_to_readable, table_as_lines


def element_plain_text(element: Mapping[str, Any]) -> str | None:
    kind = element.get("type")
    if kind == "Picture":
        return None
    text = element_text(element).strip()
    if not text:
        return None
    if kind == "Formula":
        return formula_to_readable(text) or None
    if kind == "Table":
        return table_as_lines(element, "\t")
    return text


def to_plain_text(result: Mapping[str, Any]) -> str:
    pages = []
    for page in result.get("pages") or []:
        blocks = [t for t in (element_plain_text(e) for e in page.get("elements") or []) if t]
        if blocks:
            pages.append("\n\n".join(blocks))
    return "\n\n".join(pages) + "\n" if pages else ""


def write_txt(result: Mapping[str, Any], out) -> None:
    out.write(to_plain_text(result).encode("utf-8"))
