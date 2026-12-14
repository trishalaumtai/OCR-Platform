"""What each AI document tool does with a document (contract §3.4). Called by the worker.

Every runner gets a ``RunContext`` (the task, the job, the document text per page, the model
client) and returns ``(result, pages_used)``. Model requests go through ``RunContext.ask``, which
validates the JSON reply, asks once more if it is invalid, and then gives up with
``assistant_invalid_response``. Nothing here changes the job.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from ...config import Settings
from ..compare import compact_text, compare_jobs, page_count
from ..fields import reviewed_fields
from ..llm.base import LlmClient, LlmError, LlmMessage
from . import prompts, results
from .results import InvalidReply, parse_reply
from .text import (
    Chunk,
    PageText,
    Segment,
    chunk_pages,
    detect_language,
    render_segments,
    retrieve,
    review_elements,
    total_chars,
)

log = logging.getLogger(__name__)

T = TypeVar("T")
# Find and fields read every chunk of a document this short (else only the most relevant text).
SWEEP_MAX_CHUNKS = 3
# Translation and review answer with as much text as they read: smaller chunks keep each reply
# inside the model's context window and the per-request timeout.
TRANSLATION_CHUNK_DIVISOR = 4
REVIEW_CHUNK_DIVISOR = 2
MIN_CHUNK = 1000
LENGTH_LIMITED = ("summary", "translation", "review")


class DocumentTooLong(Exception):
    """More text than AI_MAX_DOCUMENT_CHARS for a tool that must read all of it."""


INVALID = LlmError(502, "assistant_invalid_response", "The AI assistant gave an unreadable answer.")


@dataclass
class RunContext:
    task: dict
    job: dict
    llm: LlmClient
    settings: Settings
    pages: list[PageText]
    report: Callable[[dict], Awaitable[None]]  # stores progress; raises if the task is gone
    done: int = 0
    total: int = 0
    other: dict | None = None  # compare: the second document (the user's, finished)

    @property
    def tool(self) -> str:
        return self.task["tool"]

    @property
    def params(self) -> dict:
        return self.task.get("params") or {}

    @property
    def language(self) -> str:
        return self.task.get("language") or "en"

    @property
    def page_texts(self) -> dict[int, str]:
        return {p.index: p.text for p in self.pages}

    async def plan(self, requests: int) -> None:
        self.total += requests
        await self.report({"done": self.done, "total": self.total})

    async def ask(self, messages: list[LlmMessage], schema: dict, parse: Callable[[str], T]) -> T:
        """One model request with a validated reply (one retry if the reply is invalid)."""
        for attempt in (1, 2):
            try:
                value = parse(await self.llm.chat(messages, json_schema=schema))
                break
            except InvalidReply:
                pass
            except LlmError as error:
                if error.code != INVALID.code:
                    raise
            log.info("ai reply invalid", extra={"task_id": self.task["id"], "tool": self.tool, "attempt": attempt})
        else:
            raise INVALID
        self.done += 1
        await self.report({"done": self.done, "total": self.total})
        return value


def chunk_limit(tool: str, settings: Settings) -> int:
    divisor = {"translation": TRANSLATION_CHUNK_DIVISOR, "review": REVIEW_CHUNK_DIVISOR}.get(tool, 1)
    return max(MIN_CHUNK, settings.ai_chunk_chars // divisor)


def text_length(tool: str, params: dict, job: dict, pages: list[PageText]) -> int:
    """The amount of text a tool must read in full (for AI_MAX_DOCUMENT_CHARS)."""
    if tool == "review" and params.get("pages") is not None:
        wanted = set(params["pages"])
        return total_chars([p for p in pages if p.index in wanted])
    return total_chars(pages)


def source_language(params: dict, pages: list[PageText]) -> str:
    source = params.get("source") or "auto"
    if source != "auto":
        return source
    return detect_language("\n".join(p.text for p in pages))


# ── summary ─────────────────────────────────────────────────────────────────


async def run_summary(ctx: RunContext) -> tuple[dict, list[int]]:
    limit = chunk_limit("summary", ctx.settings)
    length = ctx.params.get("length", "short")
    max_points = 5 if length == "short" else 12
    valid = {p.index for p in ctx.pages}
    chunks = chunk_pages(ctx.pages, limit)

    def final_parser(text: str) -> dict:
        return results.summary_part(parse_reply(text, results.SummaryReply), valid, max_points=max_points)

    if len(chunks) == 1:
        await ctx.plan(1)
        task = prompts.summary_task(length=length, language=ctx.language, step="final")
        summary = await ctx.ask(
            prompts.build_messages("summary", render_segments(chunks[0].segments), task), prompts.SUMMARY_SCHEMA,
            final_parser,
        )
    else:
        # Map: notes on every chunk. Reduce: combine notes (in groups that fit a chunk) until one remains.
        await ctx.plan(len(chunks) + 1)
        notes: list[tuple[list[int], dict]] = []
        for number, chunk in enumerate(chunks, 1):
            task = prompts.summary_task(length=length, language=ctx.language, step="part", part=number, parts=len(chunks))

            def part_parser(text: str) -> dict:
                return results.summary_part(parse_reply(text, results.SummaryReply), valid, max_points=8)

            note = await ctx.ask(
                prompts.build_messages("summary", render_segments(chunk.segments), task), prompts.SUMMARY_SCHEMA,
                part_parser,
            )
            notes.append((chunk.pages, note))
        summary = await _combine(ctx, notes, limit, length, final_parser)
    summary["pages_covered"] = sorted(valid)
    return summary, sorted(valid)


async def _combine(ctx: RunContext, notes: list[tuple[list[int], dict]], limit: int, length: str, final_parser) -> dict:  # noqa: ANN001
    description = "notes written earlier from the OCR text of the user's document, by part"
    while True:
        groups: list[list[tuple[list[int], dict]]] = [[]]
        for note in notes:
            if groups[-1] and len(results.notes_text(groups[-1] + [note])) > limit:
                groups.append([])
            groups[-1].append(note)
        if len(groups) == 1:
            task = prompts.summary_task(length=length, language=ctx.language, step="combine")
            return await ctx.ask(
                prompts.build_messages("summary", results.notes_text(groups[0]), task, description=description),
                prompts.SUMMARY_SCHEMA, final_parser,
            )
        await ctx.plan(len(groups))
        merged = []
        for number, group in enumerate(groups, 1):
            task = prompts.summary_task(length=length, language=ctx.language, step="part", part=number, parts=len(groups))
            valid = {p.index for p in ctx.pages}

            def part_parser(text: str) -> dict:
                return results.summary_part(parse_reply(text, results.SummaryReply), valid, max_points=8)

            note = await ctx.ask(
                prompts.build_messages("summary", results.notes_text(group), task, description=description),
                prompts.SUMMARY_SCHEMA, part_parser,
            )
            pages = sorted({p for pages, _n in group for p in pages})
            merged.append((pages, note))
        notes = merged


# ── translation ─────────────────────────────────────────────────────────────


async def run_translation(ctx: RunContext) -> tuple[dict, list[int]]:
    target = ctx.params["target"]
    source = source_language(ctx.params, ctx.pages)
    chunks = chunk_pages(ctx.pages, chunk_limit("translation", ctx.settings))
    await ctx.plan(len(chunks))
    translated: dict[int, list[str]] = {}
    for chunk in chunks:
        expected = chunk.pages

        def parser(text: str, expected: list[int] = expected) -> dict[int, str]:
            return results.translated_pages(parse_reply(text, results.TranslationReply), expected)

        task = prompts.translation_task(source=source, target=target)
        pages = await ctx.ask(
            prompts.build_messages("translation", render_segments(chunk.segments), task), prompts.TRANSLATION_SCHEMA,
            parser,
        )
        for page, text in pages.items():
            translated.setdefault(page, []).append(text)
    result = {
        "source_language": source,
        "target": target,
        "pages": [{"page": page, "text": "\n\n".join(texts)} for page, texts in sorted(translated.items())],
    }
    return result, sorted(translated)


# ── question and find ───────────────────────────────────────────────────────


async def run_question(ctx: RunContext) -> tuple[dict, list[int]]:
    question = ctx.params["question"]
    segments = retrieve(ctx.pages, question, ctx.settings.ai_chunk_chars)
    used = sorted({s.page for s in segments})
    await ctx.plan(1)
    texts = ctx.page_texts

    def parser(text: str) -> dict:
        return results.question_result(parse_reply(text, results.QuestionReply), texts, set(used), ctx.language)

    task = prompts.question_task(question=question, language=ctx.language)
    result = await ctx.ask(
        prompts.build_messages("question", render_segments(segments), task), prompts.QUESTION_SCHEMA, parser
    )
    return result, used


def _sweep_or_retrieve(ctx: RunContext, query: str) -> list[list[Segment]]:
    """Every chunk when the document is short, else the text most relevant to ``query``."""
    chunks: list[Chunk] = chunk_pages(ctx.pages, ctx.settings.ai_chunk_chars)
    if len(chunks) <= SWEEP_MAX_CHUNKS:
        return [chunk.segments for chunk in chunks]
    return [retrieve(ctx.pages, query, ctx.settings.ai_chunk_chars)]


async def run_find(ctx: RunContext) -> tuple[dict, list[int]]:
    request = ctx.params["request"]
    batches = _sweep_or_retrieve(ctx, request)
    used = sorted({s.page for batch in batches for s in batch})
    texts = ctx.page_texts
    await ctx.plan(len(batches))
    items: list[dict] = []
    for batch in batches:
        batch_pages = {s.page for s in batch}

        def parser(text: str, batch_pages: set[int] = batch_pages) -> list[dict]:
            reply = parse_reply(text, results.FindReply)
            return results.found_items(reply, texts, batch_pages) if reply.found else []

        task = prompts.find_task(request=request, language=ctx.language)
        items += await ctx.ask(prompts.build_messages("find", render_segments(batch), task), prompts.FIND_SCHEMA, parser)
    items = results.dedupe(items, lambda i: (i["label"].casefold(), i["value"].casefold(), i["page"]))[:100]
    return {"items": items, "found": bool(items)}, used


# ── review ──────────────────────────────────────────────────────────────────


async def run_review(ctx: RunContext) -> tuple[dict, list[int]]:
    wanted = ctx.params.get("pages")
    elements = review_elements(ctx.job, set(wanted) if wanted is not None else None)
    limit = chunk_limit("review", ctx.settings)
    # Elements grouped into chunks; each element is one line block "[p<N>e<i>] text" under its page.
    chunks: list[list[tuple[int, int, str]]] = [[]]
    size = 0
    for element in elements:
        length = len(element[2]) + 12
        if chunks[-1] and size + length > limit:
            chunks.append([])
            size = 0
        chunks[-1].append(element)
        size += length
    chunks = [c for c in chunks if c]
    await ctx.plan(len(chunks))
    suggestions: list[dict] = []
    for chunk in chunks:
        ids = {f"p{page + 1}e{index}": (page, index, text) for page, index, text in chunk}
        lines, current = [], None
        for page, index, text in chunk:
            if page != current:
                lines.append(f"[Page {page + 1}]")
                current = page
            lines.append(f"[p{page + 1}e{index}] {text}")

        def parser(text: str, ids: dict = ids) -> list[dict]:
            return results.review_suggestions(parse_reply(text, results.ReviewReply), ids)

        suggestions += await ctx.ask(
            prompts.build_messages("review", "\n".join(lines), prompts.review_task()), prompts.REVIEW_SCHEMA, parser
        )
    suggestions = results.dedupe(
        suggestions, lambda s: (s["page"], s["element"], s["original"], s["suggestion"])
    )[: results.MAX_REVIEW_SUGGESTIONS]
    for number, suggestion in enumerate(suggestions, 1):
        suggestion["id"] = f"s{number}"
        suggestion["status"] = "pending"
    used = sorted({page for page, _i, _t in elements})
    return {"suggestions": suggestions}, used


# ── fields ──────────────────────────────────────────────────────────────────


def fields_to_ask(job: dict) -> list[dict]:
    """Fields still missing after review, and every custom field."""
    reviewed = reviewed_fields(job) or {"items": []}
    return [
        item for item in reviewed["items"]
        if item.get("status") == "missing" or str(item.get("key", "")).startswith("custom:")
    ]


async def run_fields(ctx: RunContext) -> tuple[dict, list[int]]:
    asked = fields_to_ask(ctx.job)
    if not asked or not ctx.pages:
        await ctx.plan(0)
        return {"suggestions": []}, []
    keys = [item["key"] for item in asked]
    listed = [(item["key"], str(item.get("label") or item["key"]), str(item.get("kind") or "text")) for item in asked]
    batches = _sweep_or_retrieve(ctx, " ".join(label for _k, label, _kind in listed))
    used = sorted({s.page for batch in batches for s in batch})
    texts = ctx.page_texts
    await ctx.plan(len(batches))
    found: list[dict] = []
    for batch in batches:
        batch_pages = {s.page for s in batch}

        def parser(text: str, batch_pages: set[int] = batch_pages) -> list[dict]:
            return results.field_suggestions(parse_reply(text, results.FieldsReply), set(keys), texts, batch_pages)

        found += await ctx.ask(
            prompts.build_messages("fields", render_segments(batch), prompts.fields_task(listed)),
            prompts.fields_schema(keys), parser,
        )
    found = results.dedupe(found, lambda f: (f["key"], f["value"].casefold()))[: results.MAX_FIELD_SUGGESTIONS]
    for number, suggestion in enumerate(found, 1):
        suggestion["id"] = f"s{number}"
        suggestion["status"] = "pending"
    return {"suggestions": found}, used


# ── compare ─────────────────────────────────────────────────────────────────


async def run_compare(ctx: RunContext) -> tuple[dict, list[int]]:
    """Explain the deterministic comparison of this document with ``params.other``. The model
    reads the comparison compacted to AI_CHUNK_CHARS (the changes with page numbers), never the
    whole documents."""
    if ctx.other is None:
        raise ValueError("compare needs the other document")
    comparison = await asyncio.to_thread(compare_jobs, ctx.job, ctx.other)
    text, _cut = compact_text(comparison, ctx.settings.ai_chunk_chars)
    first_pages, second_pages = page_count(ctx.job), page_count(ctx.other)
    await ctx.plan(1)

    def parser(reply: str) -> dict:
        return results.compare_result(parse_reply(reply, results.CompareReply), first_pages, second_pages)

    task = prompts.compare_task(language=ctx.language, max_differences=results.MAX_DIFFERENCES)
    description = "a list of differences computed between two OCR-recognised documents of the user"
    result = await ctx.ask(
        prompts.build_messages("compare", text, task, description=description), prompts.COMPARE_SCHEMA, parser
    )
    used = sorted(
        {c["first"]["page"] for c in comparison["changes"] if c["op"] in ("removed", "changed")}
    )
    return result, used


RUNNERS: dict[str, Callable[[RunContext], Awaitable[tuple[dict, list[int]]]]] = {
    "summary": run_summary,
    "translation": run_translation,
    "question": run_question,
    "find": run_find,
    "review": run_review,
    "fields": run_fields,
    "compare": run_compare,
}


def check_length(tool: str, params: dict, job: dict, pages: list[PageText], settings: Settings) -> None:
    if tool in LENGTH_LIMITED and text_length(tool, params, job, pages) > settings.ai_max_document_chars:
        raise DocumentTooLong


__all__: list[Any] = ["RUNNERS", "RunContext", "DocumentTooLong", "check_length", "fields_to_ask", "source_language"]
