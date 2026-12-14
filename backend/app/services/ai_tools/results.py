"""Validation of the model's JSON replies (pydantic), and turning them into stored results.

``parse_reply`` raises ``InvalidReply`` when the reply is not a JSON object of the tool's shape; the
worker then asks once more and, if that fails too, fails the task with
``assistant_invalid_response``. Items that are well-formed but wrong (a page that does not exist, a
review suggestion whose ``original`` is not in the element, an unknown field key) are dropped one by
one. Page numbers come from the model one-based and are stored zero-based.
"""

from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

from .prompts import REVIEW_REASONS
from .text import excerpt_on_page

MAX_TEXT = 4000
MAX_REVIEW_SUGGESTIONS = 200
MAX_FIELD_SUGGESTIONS = 100
MAX_VALUE_CHARS = 500
MAX_EVIDENCE_CHARS = 300


class InvalidReply(ValueError):
    """The model's reply is not valid JSON of the expected shape."""


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PagedText(_Loose):
    text: str
    pages: list[int] = []


class DateItem(_Loose):
    date: str
    description: str = ""
    pages: list[int] = []


class SummaryReply(_Loose):
    overview: str
    key_points: list[PagedText] = []
    important_dates: list[DateItem] = []
    action_items: list[PagedText] = []


class TranslatedPage(_Loose):
    page: int
    text: str


class TranslationReply(_Loose):
    pages: list[TranslatedPage]


class Citation(_Loose):
    page: int
    excerpt: str


class QuestionReply(_Loose):
    answer: str
    found: bool
    citations: list[Citation] = []


class FoundItem(_Loose):
    label: str
    value: str
    page: int | None = None
    excerpt: str = ""


class FindReply(_Loose):
    found: bool
    items: list[FoundItem] = []


class ReviewItem(_Loose):
    element: str
    original: str
    suggestion: str
    reason: str


class ReviewReply(_Loose):
    suggestions: list[ReviewItem] = []


class FieldItem(_Loose):
    key: str
    value: str
    page: int | None = None
    evidence: str = ""


class FieldsReply(_Loose):
    fields: list[FieldItem] = []


Reply = TypeVar("Reply", bound=BaseModel)
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def parse_reply(text: str, model: type[Reply]) -> Reply:
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except ValueError:
        raise InvalidReply("not JSON") from None
    if not isinstance(data, dict):
        raise InvalidReply("not a JSON object")
    try:
        return model.model_validate(data)
    except ValidationError:
        raise InvalidReply("wrong shape") from None


# ── helpers ─────────────────────────────────────────────────────────────────


def clip(text: Any, limit: int = MAX_TEXT) -> str:
    text = str(text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def to_page(number: int | None, valid: set[int]) -> int | None:
    """A one-based page number from the model -> the zero-based page, if it is one of ``valid``."""
    if not isinstance(number, int):
        return None
    index = number - 1
    return index if index in valid else None


def to_pages(numbers: list[int], valid: set[int]) -> list[int]:
    return sorted({p for p in (to_page(n, valid) for n in numbers) if p is not None})


# ── summary ─────────────────────────────────────────────────────────────────


def summary_part(reply: SummaryReply, valid: set[int], *, max_points: int) -> dict:
    overview = clip(reply.overview)
    if not overview:
        raise InvalidReply("empty overview")
    return {
        "overview": overview,
        "key_points": [
            {"text": clip(p.text), "pages": to_pages(p.pages, valid)} for p in reply.key_points if p.text.strip()
        ][:max_points],
        "important_dates": [
            {"date": clip(d.date, 200), "description": clip(d.description), "pages": to_pages(d.pages, valid)}
            for d in reply.important_dates
            if d.date.strip()
        ][:20],
        "action_items": [
            {"text": clip(a.text), "pages": to_pages(a.pages, valid)} for a in reply.action_items if a.text.strip()
        ][:20],
    }


def notes_text(parts: list[tuple[list[int], dict]]) -> str:
    """Notes on parts of a long document, for the combining step. Every point keeps its page marker."""
    blocks = []
    for number, (pages, note) in enumerate(parts, 1):
        span = f"{pages[0] + 1}-{pages[-1] + 1}" if pages else "?"
        lines = [f"[Part {number}: pages {span}]", f"Overview: {note['overview']}"]
        for point in note["key_points"]:
            lines.append(f"{_marker(point['pages'])} {point['text']}")
        for date in note["important_dates"]:
            lines.append(f"{_marker(date['pages'])} Date: {date['date']} - {date['description']}")
        for action in note["action_items"]:
            lines.append(f"{_marker(action['pages'])} Action: {action['text']}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _marker(pages: list[int]) -> str:
    return f"[Page {pages[0] + 1}]" if pages else "[Page ?]"


# ── translation ─────────────────────────────────────────────────────────────


def translated_pages(reply: TranslationReply, expected: list[int]) -> dict[int, str]:
    """Zero-based page -> translated text; every expected page must be there."""
    wanted = set(expected)
    out: dict[int, list[str]] = {}
    for item in reply.pages:
        page = to_page(item.page, wanted)
        if page is not None and item.text.strip():
            out.setdefault(page, []).append(item.text.strip())
    if set(out) != wanted:
        raise InvalidReply("pages missing")
    return {page: "\n\n".join(texts) for page, texts in out.items()}


# ── question and find ───────────────────────────────────────────────────────

NOT_FOUND_ANSWER = {
    "en": "This could not be determined from the document.",
    "ms": "Perkara ini tidak dapat ditentukan daripada dokumen.",
}


def question_result(reply: QuestionReply, page_texts: dict[int, str], used: set[int], language: str) -> dict:
    if not reply.found:
        return {"answer": NOT_FOUND_ANSWER.get(language, NOT_FOUND_ANSWER["en"]), "found": False, "citations": []}
    answer = clip(reply.answer)
    if not answer:
        raise InvalidReply("empty answer")
    citations = []
    for citation in reply.citations[:20]:
        page = to_page(citation.page, set(page_texts))
        excerpt = clip(citation.excerpt, 1000)
        if page is None or not excerpt:
            continue
        citations.append(
            {"page": page, "excerpt": excerpt, "verified": page in used and excerpt_on_page(excerpt, page_texts[page])}
        )
    return {"answer": answer, "found": True, "citations": citations}


def found_items(reply: FindReply, page_texts: dict[int, str], used: set[int]) -> list[dict]:
    items = []
    for item in reply.items[:100]:
        value = clip(item.value, 1000)
        if not value:
            continue
        page = to_page(item.page, set(page_texts))
        excerpt = clip(item.excerpt, 1000)
        verified = page is not None and page in used and excerpt_on_page(excerpt, page_texts[page])
        items.append({"label": clip(item.label, 200), "value": value, "page": page, "excerpt": excerpt, "verified": verified})
    return items


def dedupe(items: list[dict], key) -> list[dict]:  # noqa: ANN001
    seen, out = set(), []
    for item in items:
        k = key(item)
        if k not in seen:
            seen.add(k)
            out.append(item)
    return out


# ── review ──────────────────────────────────────────────────────────────────


def review_suggestions(reply: ReviewReply, elements: dict[str, tuple[int, int, str]]) -> list[dict]:
    """Suggestions whose element exists in this chunk, whose ``original`` occurs in the element's
    current text, and which really change something."""
    out = []
    for item in reply.suggestions:
        target = elements.get(item.element.strip().strip("[]").lower())
        if target is None or item.reason not in REVIEW_REASONS:
            continue
        page, element, text = target
        original, suggestion = item.original, item.suggestion
        if not original.strip() or original not in text or original == suggestion:
            continue
        if len(original) > 1000 or len(suggestion) > 1000:
            continue
        out.append({"page": page, "element": element, "original": original, "suggestion": suggestion, "reason": item.reason})
    return out


# ── fields ──────────────────────────────────────────────────────────────────


def field_suggestions(reply: FieldsReply, asked: set[str], page_texts: dict[int, str], used: set[int]) -> list[dict]:
    out = []
    for item in reply.fields:
        value = item.value.strip()
        if item.key not in asked or not value or len(value) > MAX_VALUE_CHARS:
            continue
        evidence = clip(item.evidence, MAX_EVIDENCE_CHARS)
        page = to_page(item.page, set(page_texts))
        verified = page is not None and page in used and excerpt_on_page(evidence, page_texts[page])
        out.append({"key": item.key, "value": value, "page": page, "evidence": evidence or None, "verified": verified})
    return out


# ── compare ─────────────────────────────────────────────────────────────────

MAX_DIFFERENCES = 15
IMPORTANCE = ("high", "medium", "low")


class Difference(_Loose):
    text: str
    first_pages: list[int] = []
    second_pages: list[int] = []
    importance: str = "medium"


class CompareReply(_Loose):
    overview: str
    differences: list[Difference] = []


def compare_result(reply: CompareReply, first_pages: int, second_pages: int) -> dict:
    """The explanation, with each difference citing only pages that exist in each document (the
    model's one-based page numbers stored zero-based). An empty list of differences is allowed."""
    overview = clip(reply.overview)
    if not overview:
        raise InvalidReply("empty overview")
    valid_first, valid_second = set(range(first_pages)), set(range(second_pages))
    differences = []
    for item in reply.differences:
        text = clip(item.text, 1000)
        importance = item.importance.strip().lower()
        if not text or importance not in IMPORTANCE:
            continue
        differences.append({
            "text": text,
            "first_pages": to_pages(item.first_pages, valid_first),
            "second_pages": to_pages(item.second_pages, valid_second),
            "importance": importance,
        })
    return {"overview": overview, "differences": differences[:MAX_DIFFERENCES]}
