"""Plain text (.txt): UTF-8 without a byte-order mark, LF line endings, ending with one newline.

- Order: pages in order, elements in the OCR's reading order (never re-sorted or merged).
- Blocks (paragraphs, headings, captions, tables, formulas) are separated by exactly one blank
  line. Line breaks inside an element are kept (addresses, poems, signatures); trailing spaces
  are removed and runs of empty lines inside an element shrink to one, so there are never two
  blank lines in a row. Punctuation, Unicode and maths symbols are kept as written.
- Consecutive list items (``raw_type`` list-item) form one block, one item per line, each with
  "- " unless the item already starts with its own marker ("•", "1.", "a)" ...).
- Tables: one row per line, cells separated by a tab (pastes into a spreadsheet as columns).
  Every row has the same number of cells; a merged cell keeps its text in its first cell and
  the cells it covers are empty, so columns stay aligned. A table that cannot be read as a grid
  is written as its source text, never left out.
- Formulas: their readable Unicode form (``x = (−b ± √(b² − 4ac)) / (2a)``).
- Pictures: only text recognised inside the picture (it is on the page); generated descriptions
  are not document text and are left out. Captions are ordinary blocks.
- Page headers, footers and footnotes are kept where the OCR found them, as ordinary blocks.
- Several pages: a separator line "--- Page 2 of 5 ---" (English or Malay) before every page
  but the first, so the text stays easy to cite; empty pages are skipped. One page: none.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from .common import Labels, element_text, formula_to_readable, page_label, raw_type, table_as_lines

# An item that already starts with a marker: "-", "•", "1.", "(2)", "a)", "iv." ...
_LIST_MARKER = re.compile(r"^(?:[-*•·▪‣◦–—]\s|\(?(?:\d{1,3}|[A-Za-z]|[ivxlcIVXLC]{1,6})[.)]\s)")


def _tidy(text: str) -> str:
    """Trailing spaces removed, at most one empty line in a row, no empty first/last line."""
    lines = [line.rstrip() for line in text.split("\n")]
    out: list[str] = []
    for line in lines:
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


def element_plain_text(element: Mapping[str, Any]) -> str | None:
    kind = element.get("type")
    text = element_text(element).strip()
    if not text:
        return None
    if kind == "Formula":
        return formula_to_readable(text) or None
    if kind == "Table":
        return table_as_lines(element, "\t")
    return _tidy(text) or None


def _is_list_item(element: Mapping[str, Any]) -> bool:
    return raw_type(element) == "list-item" and element.get("type") in (None, "Text")


def _list_line(text: str) -> str:
    text = " ".join(text.split("\n"))
    return text if _LIST_MARKER.match(text) else f"- {text}"


def page_blocks(page: Mapping[str, Any]) -> list[str]:
    blocks: list[str] = []
    items: list[str] = []
    for element in page.get("elements") or []:
        text = element_plain_text(element)
        if text and _is_list_item(element):
            items.append(_list_line(text))
            continue
        if items:
            blocks.append("\n".join(items))
            items = []
        if text:
            blocks.append(text)
    if items:
        blocks.append("\n".join(items))
    return blocks


def to_plain_text(result: Mapping[str, Any], language: str = "en") -> str:
    t = Labels(language)
    pages = list(result.get("pages") or [])
    parts: list[str] = []
    for page in pages:
        blocks = page_blocks(page)
        if not blocks:
            continue
        if len(pages) > 1 and (parts or page_label(page) != 1):
            parts.append(f"--- {t('page_of', n=page_label(page), total=len(pages))} ---")
        parts.append("\n\n".join(blocks))
    return "\n\n".join(parts) + "\n" if parts else ""


def write_txt(result: Mapping[str, Any], out, language: str = "en") -> None:
    out.write(to_plain_text(result, language).encode("utf-8"))
