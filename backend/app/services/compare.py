"""Deterministic comparison of two finished documents (Priority 2 contract §C1).

``compare_jobs(first, second)`` reads both jobs' reviewed results (the user's text corrections
applied, via ``exports.common.reviewed_result``) and returns the ``Comparison`` the API sends:

- ``changes``: a line diff. One line per text line of every Title, Section-header, Text and
  Caption element, plus one line per table row (cells joined by `` | ``). Lines are compared with
  whitespace and case normalised (``difflib.SequenceMatcher(autojunk=False)``). In a ``replace``
  block lines are paired in order (``_pair_block``); extra lines are added or removed, and lines
  whose word similarity is below ``MIN_RATIO`` are shown as removed / added instead of changed (a
  line may look a few lines ahead for its partner, so one inserted row does not turn every later
  line of the block into removed + added). A changed pair
  carries word-level ``segments`` (equal / insert / delete) for highlighting. Runs of equal lines
  are collapsed into ``{"op": "equal", "count": n}``.
- ``numbers`` and ``dates``: from changed pairs only. Amounts, percentages and plain numbers (and,
  separately, dates found by the key-information date detector, ``fields.rules.find_dates``) are
  aligned in order within the pair; the ones that differ at the same position are listed.
- ``structure``: page count, headings only in one of the documents, the number of tables,
  pictures and formulas, and the shape (rows x columns) of tables with the same number.
- ``fields``: reviewed key information per field key, only when both documents have it, only the
  fields whose values differ.

The work is bounded: at most ``MAX_LINES`` lines per side are compared, at most ``MAX_CHANGES``
change entries are returned and text is clipped to ``MAX_TEXT`` characters; ``truncated`` says
when a limit cut something. Pure functions, no I/O, nothing logged.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Mapping

from .exports.common import document_name, element_text, parse_latex_table, reviewed_result, table_as_lines
from .fields import reviewed_fields
from .fields.catalogue import FIELDS
from .fields.rules import find_dates

VERSION = 1
MAX_LINES = 20_000
MAX_CHANGES = 3_000
MAX_TEXT = 1_000
MAX_CONTEXT = 200
MAX_LIST = 1_000  # numbers, dates
MAX_HEADINGS = 100
MIN_RATIO = 0.4
LOOKAHEAD = 8  # replace blocks: how far ahead a line looks for its changed partner
# The line diff is quadratic in lines repeated many times in both documents (e.g. thousands of
# "Total" lines). Above this much estimated work, lines repeated more than ``FREQUENT`` times in the
# second document cannot anchor a match (difflib "junk"; they are still matched next to other
# lines and paired in replace blocks), which keeps the diff fast.
MAX_MATCH_WORK = 2_000_000
FREQUENT = 50

TEXT_KINDS = {"Title": "title", "Section-header": "heading", "Text": "text", "Caption": "caption"}

_CURRENCY = r"(?:US\$|S\$|RM|MYR|USD|SGD|EUR|GBP|[$€£])"
# An amount, a percentage or a plain number; never part of a word or code (INV-2024-001, 012-345).
_NUMBER = re.compile(
    r"(?<![\w/.\-])(?:" + _CURRENCY + r"\s?)?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s?%)?(?![\w/\-]|[.,]\d)"
)
_TOKEN = re.compile(r"\S+\s*")


@dataclass(frozen=True)
class Line:
    page: int  # zero-based
    kind: str  # title | heading | text | caption | table_row
    text: str
    key: str  # whitespace- and case-normalised


@dataclass
class _Document:
    lines: list[Line] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    tables: list[tuple[int, int] | None] = field(default_factory=list)  # (rows, columns) or None
    pictures: int = 0
    formulas: int = 0


def normalise(text: str) -> str:
    return " ".join(text.casefold().split())


def _page_index(page: Mapping[str, Any]) -> int:
    number = page.get("page_number")
    return number if isinstance(number, int) else 0


def page_count(job: Mapping[str, Any]) -> int:
    """The document's number of pages (as stored with the job, else as in its result)."""
    pages = job.get("pages")
    if isinstance(pages, int) and not isinstance(pages, bool) and pages > 0:
        return pages
    result = job.get("result") if isinstance(job.get("result"), Mapping) else {}
    count = result.get("page_count")
    if isinstance(count, int) and not isinstance(count, bool) and count > 0:
        return count
    listed = [p for p in (result.get("pages") or []) if isinstance(p, Mapping)]
    return max([len(listed)] + [_page_index(p) + 1 for p in listed])


def _read(job: Mapping[str, Any]) -> _Document:
    doc = _Document()
    for page in reviewed_result(job).get("pages") or []:
        index = _page_index(page)
        for element in page.get("elements") or []:
            kind = element.get("type")
            if kind == "Picture":
                doc.pictures += 1
                continue
            if kind == "Formula":
                doc.formulas += 1
                continue
            if kind == "Table":
                text = element_text(element)
                parsed = parse_latex_table(text) if text.strip() else None
                doc.tables.append((len(parsed.rows), parsed.width) if parsed and parsed.rows else None)
                rows = table_as_lines(element, " | ") if text.strip() else ""
                for row in rows.split("\n"):
                    row = " ".join(row.split())
                    if row.replace("|", "").strip():
                        doc.lines.append(Line(index, "table_row", row, normalise(row)))
                continue
            line_kind = TEXT_KINDS.get(kind)
            if line_kind is None:
                continue
            text = element_text(element)
            if line_kind in ("title", "heading") and text.strip():
                doc.headings.append(" ".join(text.split()))
            for raw in text.split("\n"):
                line = " ".join(raw.split())
                if line:
                    doc.lines.append(Line(index, line_kind, line, normalise(line)))
    return doc


def clip(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _meta(job: Mapping[str, Any]) -> dict:
    return {
        "job_id": job.get("id"),
        "name": document_name(job),
        "pages": page_count(job),
        "goal": job.get("goal"),
        "completed_at": job.get("completed_at"),
    }


# ── word-level detail of a changed pair ─────────────────────────────────────


def _tokens(text: str) -> tuple[list[str], list[str]]:
    """The words of ``text`` (each with the whitespace after it) and their comparison keys."""
    tokens = _TOKEN.findall(text)
    return tokens, [t.strip().casefold() for t in tokens]


def _similar(a: tuple[list[str], list[str]], b: tuple[list[str], list[str]]) -> SequenceMatcher | None:
    """A word matcher for the pair when its similarity is at least ``MIN_RATIO``, else None (cheap
    upper bounds first)."""
    matcher = SequenceMatcher(None, a[1], b[1], autojunk=False)
    if matcher.real_quick_ratio() < MIN_RATIO or matcher.quick_ratio() < MIN_RATIO:
        return None
    return matcher if matcher.ratio() >= MIN_RATIO else None


def _segments(matcher: SequenceMatcher, a: list[str], b: list[str]) -> list[dict]:
    """The word segments (equal / delete / insert) that turn ``a`` into ``b``."""
    out: list[dict] = []

    def add(op: str, text: str) -> None:
        if not text:
            return
        if out and out[-1]["op"] == op:
            out[-1]["text"] += text
        else:
            out.append({"op": op, "text": text})

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            add("equal", "".join(b[j1:j2]))
        else:
            add("delete", "".join(a[i1:i2]))
            add("insert", "".join(b[j1:j2]))
    return out


# ── numbers and dates in a changed pair ─────────────────────────────────────


def _numbers(text: str) -> list[str]:
    dates = [(a, b) for a, b, _t, _n in find_dates(text)]
    found = []
    for match in _NUMBER.finditer(text):
        start, end = match.span()
        if any(start < b and a < end for a, b in dates):
            continue
        found.append(match.group(0).strip())
    return found


def _number_key(value: str) -> str:
    return re.sub(r"[\s,]", "", value).casefold()


def _aligned_differences(first: list[Any], second: list[Any], key) -> list[tuple[Any, Any]]:  # noqa: ANN001
    """Pairs of items that differ at the same position once both lists are aligned in order."""
    matcher = SequenceMatcher(None, [key(x) for x in first], [key(x) for x in second], autojunk=False)
    pairs = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "replace":
            pairs.extend(zip(first[i1:i2], second[j1:j2]))
    return pairs


# ── structure and fields ────────────────────────────────────────────────────


def _only_in(source: list[str], other: list[str]) -> list[str]:
    """Headings of ``source`` missing from ``other`` (each occurrence counted once)."""
    remaining: dict[str, int] = {}
    for heading in other:
        remaining[normalise(heading)] = remaining.get(normalise(heading), 0) + 1
    out = []
    for heading in source:
        key = normalise(heading)
        if remaining.get(key):
            remaining[key] -= 1
        else:
            out.append(clip(heading, MAX_CONTEXT))
    return out[:MAX_HEADINGS]


def _shape(shape: tuple[int, int] | None) -> str:
    return f"{shape[0]}×{shape[1]}" if shape else "?"


def _structure(first: _Document, second: _Document, first_pages: int, second_pages: int) -> list[dict]:
    out: list[dict] = []
    if first_pages != second_pages:
        out.append({"kind": "pages", "first": first_pages, "second": second_pages, "detail": None})
    removed, added = _only_in(first.headings, second.headings), _only_in(second.headings, first.headings)
    if removed or added:
        out.append({"kind": "headings", "first": removed, "second": added, "detail": None})
    for kind, a, b in (("tables", len(first.tables), len(second.tables)),
                       ("pictures", first.pictures, second.pictures),
                       ("formulas", first.formulas, second.formulas)):
        if a != b:
            out.append({"kind": kind, "first": a, "second": b, "detail": None})
    for number, (a, b) in enumerate(zip(first.tables, second.tables), 1):
        if a is not None and b is not None and a != b:
            # detail: the table's number (1-based over the document, as in exports and the review page)
            out.append({"kind": "table_shape", "first": _shape(a), "second": _shape(b), "detail": str(number)})
    return out


def _field_values(item: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    shown, keys = [], []
    for value in item.get("values") or []:
        text = str(value.get("value") or "").strip()
        if not text:
            continue
        shown.append(text)
        normalized = value.get("normalized")
        keys.append(str(normalized) if normalized else normalise(text))
    return shown, keys


def _fields(first: Mapping[str, Any], second: Mapping[str, Any]) -> list[dict] | None:
    a, b = reviewed_fields(first), reviewed_fields(second)
    if a is None or b is None:
        return None
    items_a = {item["key"]: item for item in a.get("items") or [] if isinstance(item, Mapping)}
    items_b = {item["key"]: item for item in b.get("items") or [] if isinstance(item, Mapping)}
    out = []
    for key in list(items_a) + [k for k in items_b if k not in items_a]:
        shown_a, keys_a = _field_values(items_a.get(key) or {})
        shown_b, keys_b = _field_values(items_b.get(key) or {})
        if sorted(keys_a) == sorted(keys_b):
            continue
        definition = FIELDS.get(key)
        if definition is not None:
            label: Any = {"en": definition.en, "ms": definition.ms}
        else:  # a custom field: the user's own label
            label = str((items_a.get(key) or items_b.get(key) or {}).get("label") or key)
        out.append({"key": key, "label": label, "first": shown_a, "second": shown_b})
    return out


# ── the comparison ──────────────────────────────────────────────────────────


class _Changes:
    def __init__(self) -> None:
        self.entries: list[dict] = []
        self.capped = False
        self.counts = {"added": 0, "removed": 0, "changed": 0, "unchanged": 0}

    @property
    def full(self) -> bool:
        return len(self.entries) >= MAX_CHANGES

    def _push(self, entry: dict) -> None:
        if len(self.entries) >= MAX_CHANGES:
            self.capped = True
        else:
            self.entries.append(entry)

    def equal(self, count: int) -> None:
        self.counts["unchanged"] += count
        if self.entries and self.entries[-1]["op"] == "equal":
            self.entries[-1]["count"] += count
        else:
            self._push({"op": "equal", "count": count})

    def added(self, line: Line) -> None:
        self.counts["added"] += 1
        self._push({"op": "added", "second": {"page": line.page, "text": clip(line.text)}})

    def removed(self, line: Line) -> None:
        self.counts["removed"] += 1
        self._push({"op": "removed", "first": {"page": line.page, "text": clip(line.text)}})

    def changed(self, a: Line, b: Line, segments: list[dict]) -> None:
        self.counts["changed"] += 1
        self._push({"op": "changed", "first": {"page": a.page, "text": clip(a.text)},
                    "second": {"page": b.page, "text": clip(b.text)}, "segments": segments})


def _frequent(keys_a: list[str], keys_b: list[str]):  # noqa: ANN202
    """None normally; for pathological repetition, a junk test for the most repeated lines."""
    counts_a, counts_b = Counter(keys_a), Counter(keys_b)
    work = sum(n * counts_b.get(key, 0) for key, n in counts_a.items())
    if work <= MAX_MATCH_WORK:
        return None
    frequent = {key for key, n in counts_b.items() if n > FREQUENT}
    return frequent.__contains__


def _pair_block(block_a: list[Line], block_b: list[Line], changes: _Changes, changed) -> None:  # noqa: ANN001
    """A ``replace`` block: lines are paired in order. Each first-document line is paired with the
    next second-document line (looking at most ``LOOKAHEAD`` lines ahead) whose word similarity is
    at least ``MIN_RATIO``; the second-document lines it skips are added. A line with no such
    partner is removed, and second-document lines left over at the end are added."""
    tokens_b = [_tokens(clip(line.text)) for line in block_b]
    j = 0
    for line in block_a:
        tokens_a = _tokens(clip(line.text))
        found = None
        for k in range(j, min(j + LOOKAHEAD, len(block_b))):
            if block_b[k].key == line.key:  # only possible when repeated lines were not anchors
                found = (k, None)
                break
            matcher = _similar(tokens_a, tokens_b[k])
            if matcher is not None:
                found = (k, matcher)
                break
        if found is None:
            changes.removed(line)
            continue
        k, matcher = found
        for skipped in block_b[j:k]:
            changes.added(skipped)
        if matcher is None:
            changes.equal(1)
        else:
            changed(line, block_b[k], matcher, tokens_a[0], tokens_b[k][0])
        j = k + 1
    for line in block_b[j:]:
        changes.added(line)


def compare_jobs(first: Mapping[str, Any], second: Mapping[str, Any]) -> dict:
    """The Comparison of two finished jobs (CPU-bound: call it in a thread)."""
    doc_a, doc_b = _read(first), _read(second)
    truncated = len(doc_a.lines) > MAX_LINES or len(doc_b.lines) > MAX_LINES
    lines_a, lines_b = doc_a.lines[:MAX_LINES], doc_b.lines[:MAX_LINES]
    changes = _Changes()
    numbers: list[dict] = []
    dates: list[dict] = []

    def changed(a: Line, b: Line, matcher: SequenceMatcher, tokens_a: list[str], tokens_b: list[str]) -> None:
        # Past a cap only the counts are kept, so the detail is not computed any more.
        changes.changed(a, b, [] if changes.full else _segments(matcher, tokens_a, tokens_b))
        context = clip(b.text, MAX_CONTEXT)
        if len(numbers) <= MAX_LIST:
            for x, y in _aligned_differences(_numbers(a.text), _numbers(b.text), _number_key):
                numbers.append({"first": x, "second": y, "first_page": a.page, "second_page": b.page,
                                "context": context})
        if len(dates) > MAX_LIST:
            return
        for x, y in _aligned_differences(find_dates(a.text), find_dates(b.text), lambda d: normalise(d[2])):
            dates.append({"first": x[2], "second": y[2], "first_normalized": x[3], "second_normalized": y[3],
                          "first_page": a.page, "second_page": b.page, "context": context})

    keys_a, keys_b = [line.key for line in lines_a], [line.key for line in lines_b]
    matcher = SequenceMatcher(_frequent(keys_a, keys_b), keys_a, keys_b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            changes.equal(i2 - i1)
        elif tag == "delete":
            for line in lines_a[i1:i2]:
                changes.removed(line)
        elif tag == "insert":
            for line in lines_b[j1:j2]:
                changes.added(line)
        else:
            _pair_block(lines_a[i1:i2], lines_b[j1:j2], changes, changed)

    pages_a, pages_b = page_count(first), page_count(second)
    structure = _structure(doc_a, doc_b, pages_a, pages_b)
    fields = _fields(first, second)
    truncated = truncated or changes.capped or len(numbers) > MAX_LIST or len(dates) > MAX_LIST
    counts = changes.counts
    differs = counts["added"] or counts["removed"] or counts["changed"] or structure or fields
    identical = not differs and [x.key for x in doc_a.lines] == [x.key for x in doc_b.lines]
    numbers, dates = numbers[:MAX_LIST], dates[:MAX_LIST]
    return {
        "v": VERSION,
        "first": _meta(first),
        "second": _meta(second),
        "identical": bool(identical),
        "summary": {**counts, "numbers": len(numbers), "dates": len(dates), "structure": len(structure)},
        "changes": changes.entries,
        "numbers": numbers,
        "dates": dates,
        "structure": structure,
        "fields": fields,
        "truncated": bool(truncated),
    }


# ── a compact text form for the AI explanation ──────────────────────────────


def _quote(text: str, limit: int = 300) -> str:
    return '"' + clip(" ".join(text.split()), limit) + '"'


def compact_text(comparison: Mapping[str, Any], limit: int) -> tuple[str, bool]:
    """The comparison as short text lines for the model (pages one-based), at most ``limit``
    characters. Returns the text and whether something was left out."""
    first, second = comparison["first"], comparison["second"]
    summary = comparison["summary"]
    head = [
        f"First document: {first['pages']} page(s). Second document: {second['pages']} page(s).",
        f"Lines: {summary['added']} added, {summary['removed']} removed, {summary['changed']} changed, "
        f"{summary['unchanged']} unchanged.",
    ]
    if comparison.get("identical"):
        head.append("The recognised text of the two documents is identical.")
    body: list[str] = []
    for item in comparison.get("structure") or []:
        kind, a, b = item["kind"], item["first"], item["second"]
        if kind == "headings":
            for heading in a:
                body.append(f"STRUCTURE: heading only in the first document: {_quote(heading, 200)}")
            for heading in b:
                body.append(f"STRUCTURE: heading only in the second document: {_quote(heading, 200)}")
        elif kind == "table_shape":
            body.append(f"STRUCTURE: table {item['detail']} is {a} (rows×columns) in the first, {b} in the second")
        else:
            body.append(f"STRUCTURE: number of {kind}: {a} in the first, {b} in the second")
    for item in comparison.get("fields") or []:
        label = item["label"]["en"] if isinstance(item["label"], Mapping) else item["label"]
        a = "; ".join(item["first"]) or "(none)"
        b = "; ".join(item["second"]) or "(none)"
        body.append(f"KEY INFORMATION: {_quote(label, 100)}: first {_quote(a, 200)}, second {_quote(b, 200)}")
    for change in comparison.get("changes") or []:
        op = change["op"]
        if op == "equal":
            body.append(f"({change['count']} unchanged line(s))")
        elif op == "added":
            body.append(f"[Second p{change['second']['page'] + 1}] ADDED: {_quote(change['second']['text'])}")
        elif op == "removed":
            body.append(f"[First p{change['first']['page'] + 1}] REMOVED: {_quote(change['first']['text'])}")
        else:
            body.append(
                f"[First p{change['first']['page'] + 1} | Second p{change['second']['page'] + 1}] CHANGED: "
                f"{_quote(change['first']['text'])} -> {_quote(change['second']['text'])}"
            )
    text = "\n".join(head)
    cut = bool(comparison.get("truncated"))
    for line in body:
        if len(text) + 1 + len(line) > limit - 40:
            cut = True
            break
        text += "\n" + line
    if cut:
        text += "\n(More differences exist but are not shown.)"
    return text, cut
