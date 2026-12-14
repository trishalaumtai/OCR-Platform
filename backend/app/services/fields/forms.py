"""Form fields and checkboxes read from a document's text (Priority 2 contract §B1).

Both are pure, deterministic functions of the reviewed OCR result (the user's text corrections
applied). Nothing is invented and nothing is logged: every entry is a piece of document text with
the page, element and line it came from.

- ``form_fields(result)``: every labelled line ("Label: value", the label at most 8 words and 60
  characters, the value not empty) and every table row with exactly two filled cells, in reading
  order. Headings, captions, page headers/footers and lines holding checkboxes are left out. Duplicates (same
  label and value) are dropped.
- ``checkboxes(result)``: the boxes the OCR wrote as glyphs (``☐ ☒ ☑ [x] [ ] ( ) ...``), with
  their label and, when one can be told, their group ("Gender:"). The OCR has no checkbox element:
  a box it returned as a picture, or did not see, is not found. So the list can miss ticks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from ..exports.common import element_text, parse_latex_table, raw_type

MAX_FORM_FIELDS = 300
MAX_CHECKBOXES = 300
MAX_FORM_LABEL = 120
MAX_FORM_VALUE = 500
MAX_EVIDENCE = 300
MAX_CHECKBOX_LABEL = 200
MAX_GROUP = 120
MAX_LABEL_WORDS = 8
MAX_LABEL_CHARS = 60
MAX_GROUP_WORDS = 6
GROUP_DISTANCE = 4  # a group label line is at most this many elements before its first box

UNCHECKED_GLYPHS = "☐□▢❏"
CHECKED_GLYPHS = "☑☒✓✔✗✘⊠■"

# One box. Single glyph characters anywhere; bracketed ones ("[x]", "[ ]", "( )", "(x)") only at the
# start of a word, so "f(x)" or "a[ ]" in other text are not boxes.
_GLYPH = re.compile(
    r"(?P<unchecked>[" + UNCHECKED_GLYPHS + r"])"
    r"|(?P<checked>[" + CHECKED_GLYPHS + r"])"
    r"|(?<![^\s:;,|/])(?:"
    r"(?P<unchecked_bracket>\[\s{0,2}\]|\(\s{1,2}\))"
    r"|(?P<checked_bracket>\[\s?[xX✓✔]\s?\]|\(\s?[xX✓✔]\s?\))"
    r")"
)
_SEPARATORS = " \t,;|/-–—·•"
_COLONS = ":："
_LEADING_NUMBERING = re.compile(r"^\s*(?:(?:\d{1,2}|[a-z])[.)]\s+|[•\-–*]\s+)", re.I)
_FORM_LINE = re.compile(r"^(?P<label>[^:：]{1,80}?)\s*[:：](?P<rest>.*)$")
_HAS_LETTER = re.compile(r"[^\W\d_]")
_HAS_ALNUM = re.compile(r"[^\W_]")
_SKIPPED_TYPES = {"Picture", "Formula", "Title", "Section-header", "Caption"}  # never form fields
_FURNITURE = {"page-header", "page-footer"}


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _one_line(text: str) -> str:
    return " ".join(text.split())


@dataclass
class _Unit:
    """One line of text (or one table cell) of the document, in reading order."""

    page: int
    element: int
    text: str
    row_label: str | None = None  # a table cell: the first cell of its row (when it is another cell)
    in_table: bool = False


def _page_number(page: Mapping[str, Any]) -> int:
    number = page.get("page_number")
    return number if isinstance(number, int) and not isinstance(number, bool) and number >= 0 else 0


def _units(result: Mapping[str, Any]) -> list[_Unit]:
    units: list[_Unit] = []
    for page in result.get("pages") or []:
        if not isinstance(page, Mapping):
            continue
        number = _page_number(page)
        for index, element in enumerate(page.get("elements") or []):
            if not isinstance(element, Mapping):
                continue
            kind = element.get("type")
            if kind in ("Picture", "Formula"):
                continue
            if raw_type(element) in _FURNITURE:
                continue
            text = element_text(element)
            if kind == "Table":
                parsed = parse_latex_table(text) if text.strip() else None
                if parsed is None:
                    continue
                for row in parsed.rows:
                    cells = [cell.strip() for cell in row]
                    first = next((c for c, cell in enumerate(cells) if cell), None)
                    for c, cell in enumerate(cells):
                        if cell:
                            label = cells[first] if first is not None and c != first else None
                            units.append(_Unit(number, index, cell, row_label=label, in_table=True))
                continue
            for raw in text.split("\n"):
                line = raw.strip()
                if line:
                    units.append(_Unit(number, index, line))
    return units


# ── Form fields ───────────────────────────────────────────────────────────────


def _form_label(label: str) -> str | None:
    label = _LEADING_NUMBERING.sub("", label, count=1).strip()
    if not label or not _HAS_LETTER.search(label):
        return None
    if len(label) > MAX_LABEL_CHARS or len(label.split()) > MAX_LABEL_WORDS:
        return None
    return label


def _labelled_line(text: str) -> tuple[str, str] | None:
    match = _FORM_LINE.match(text)
    if not match:
        return None
    raw_label, rest = match.group("label"), match.group("rest")
    if not rest[:1].isspace() and rest:
        # "10:30", "https://...", "Ratio 3:1" are not labels; "Name:Ali" still is.
        if raw_label[-1:].isdigit() or rest[:1].isdigit() or rest[:1] in "/\\":
            return None
    label = _form_label(raw_label)
    value = rest.strip()
    if label is None or not _HAS_ALNUM.search(value):  # "Name: ________" is an empty field
        return None
    return label, value


def form_fields(result: Mapping[str, Any]) -> list[dict]:
    """Every labelled line and two-cell table row, in reading order (stored shape, ids f1, f2...)."""
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(label: str, value: str, unit: _Unit, evidence: str) -> None:
        key = (_one_line(label).casefold(), _one_line(value).casefold())
        if key in seen:
            return
        seen.add(key)
        out.append({
            "id": f"f{len(out) + 1}",
            "label": _clip(_one_line(label), MAX_FORM_LABEL),
            "value": _clip(value, MAX_FORM_VALUE),
            "page": unit.page,
            "element": unit.element,
            "evidence": _clip(evidence, MAX_EVIDENCE),
        })

    for page in result.get("pages") or []:
        if not isinstance(page, Mapping):
            continue
        number = _page_number(page)
        for index, element in enumerate(page.get("elements") or []):
            if len(out) >= MAX_FORM_FIELDS:
                return out
            if not isinstance(element, Mapping) or element.get("type") in _SKIPPED_TYPES:
                continue
            if raw_type(element) in _FURNITURE:
                continue
            text = element_text(element)
            unit = _Unit(number, index, "")
            if element.get("type") == "Table":
                parsed = parse_latex_table(text) if text.strip() else None
                if parsed is None:
                    continue
                for row in parsed.rows:
                    filled = [cell.strip() for cell in row if cell.strip()]
                    if len(filled) == 2 and not any(_GLYPH.search(cell) for cell in filled):
                        label = filled[0].rstrip(_COLONS + " ")
                        if _HAS_LETTER.search(label) and _HAS_ALNUM.search(filled[1]):
                            add(label, filled[1], unit, f"{filled[0]} | {filled[1]}")
                    else:
                        for cell in filled:
                            if not _GLYPH.search(cell):
                                found = _labelled_line(_one_line(cell))
                                if found:
                                    add(found[0], found[1], unit, cell)
                    if len(out) >= MAX_FORM_FIELDS:
                        return out
                continue
            for raw in text.split("\n"):
                line = raw.strip()
                if not line or _GLYPH.search(line):
                    continue
                found = _labelled_line(line)
                if found:
                    add(found[0], found[1], unit, line)
                    if len(out) >= MAX_FORM_FIELDS:
                        return out
    return out


# ── Checkboxes ────────────────────────────────────────────────────────────────


def _is_checked(match: re.Match) -> bool:
    return match.group("checked") is not None or match.group("checked_bracket") is not None


def _label_text(text: str) -> str:
    return _one_line(text).strip(_SEPARATORS)


def _group_text(text: str) -> str | None:
    text = _one_line(text).rstrip()
    if not text or text[-1] not in _COLONS:
        return None
    group = _LEADING_NUMBERING.sub("", text.rstrip(_COLONS + " "), count=1).strip()
    return _clip(group, MAX_GROUP) if group and _HAS_ALNUM.search(group) else None


def _boxes_in(text: str) -> tuple[list[tuple[bool, str]], str | None] | None:
    """The boxes on one line, as (checked, label), and the line's own group; None without boxes."""
    matches = list(_GLYPH.finditer(text))
    if not matches:
        return None
    prefix = text[: matches[0].start()].strip()
    tail = text[matches[-1].end():]
    between = [text[a.end(): b.start()] for a, b in zip(matches, matches[1:])]
    boxes: list[tuple[bool, str]] = []
    group: str | None = None
    if not _label_text(tail) and prefix and prefix[-1] not in _COLONS:
        # "Yes ☐ No ☒": each label is written before its box.
        first = prefix
        for colon in _COLONS:
            if colon in first:
                head, _, first = first.rpartition(colon)
                group = _group_text(head + ":")
                break
        labels = [first] + between
    else:
        # "☐ Male ☒ Female", "Gender: [x] Male [ ] Female": each label follows its box.
        group = _group_text(prefix) if prefix else None
        labels = between + [tail]
    for match, label in zip(matches, labels):
        boxes.append((_is_checked(match), _label_text(label)))
    return boxes, group


def checkboxes(result: Mapping[str, Any]) -> list[dict]:
    """Every checkbox written as a glyph, in reading order (stored shape, ids c1, c2...)."""
    units = _units(result)
    out: list[dict] = []
    for position, unit in enumerate(units):
        found = _boxes_in(unit.text)
        if found is None:
            continue
        boxes, group = found
        if group is None:
            group = _table_group(unit) if unit.in_table else _preceding_group(units, position)
        for checked, label in boxes:
            if not label or not _HAS_ALNUM.search(label):
                continue  # a box without a readable label says nothing
            out.append({
                "id": f"c{len(out) + 1}",
                "label": _clip(label, MAX_CHECKBOX_LABEL),
                "group": group,
                "checked": checked,
                "page": unit.page,
                "element": unit.element,
                "evidence": _clip(unit.text, MAX_EVIDENCE),
            })
            if len(out) >= MAX_CHECKBOXES:
                return out
    return out


def _table_group(unit: _Unit) -> str | None:
    """A box in a table cell: the row's first cell names its group ("Gender | ☐ Male ☒ Female")."""
    label = unit.row_label
    if not label or _GLYPH.search(label):
        return None
    group = label.rstrip(_COLONS + " ").strip()
    return _clip(group, MAX_GROUP) if group and _HAS_ALNUM.search(group) else None


def _preceding_group(units: list[_Unit], position: int) -> str | None:
    """The nearest text line before the box that ends in ":" (at most 6 words), on the same page,
    at most 4 elements back, with only other checkbox lines between them."""
    unit = units[position]
    for index in range(position - 1, -1, -1):
        other = units[index]
        if other.page != unit.page or other.in_table or unit.element - other.element > GROUP_DISTANCE:
            return None
        if _GLYPH.search(other.text):
            continue  # an earlier option of the same question
        text = _one_line(other.text)
        if len(text.split()) > MAX_GROUP_WORDS:
            return None
        return _group_text(text)
    return None
