"""The document text the AI tools send, and the deterministic helpers around it.

- ``document_pages``: the reviewed OCR result (the user's corrections applied, via
  ``exports.common.reviewed_result``) as plain text per page. Headings become Markdown ``#``/``##``
  lines, tables become rows of cells separated by `` | ``. Pages without text are left out.
- ``chunk_pages``: whole pages packed into chunks of at most ``limit`` characters; a page longer
  than that is split at line (then word) boundaries into several parts. Nothing is ever dropped.
- ``retrieve``: the parts most relevant to a question (term overlap; English and Malay stop words
  removed, numbers kept), up to ``limit`` characters, always at least the best one.
- ``detect_language``: English, Malay or other, from stop-word counts (deterministic).
- ``excerpt_on_page``: whether a quoted excerpt really is on a page (whitespace and case ignored).

Pure functions; nothing here logs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from ..exports.common import element_text, reviewed_result, table_as_lines

# Element types never sent for OCR review (their text is markup or generated).
NOT_REVIEWED = frozenset({"Table", "Picture", "Formula"})

EN_STOP = frozenset(
    "a an the and or but of to in on at by for with from as is are was were be been being it its this that these "
    "those there here which who whom what when where why how not no do does did done have has had will would can "
    "could should may might must shall i you he she we they me him her us them my your his our their if then than "
    "so such into onto over under about after before also only very more most any all each other some".split()
)
MS_STOP = frozenset(
    "dan yang di ke dari untuk dengan ini itu dalam pada adalah ialah oleh atau kepada bagi telah akan tidak bukan "
    "juga sudah belum boleh dapat ada iaitu serta seperti antara apabila jika kerana tetapi namun lagi masih para "
    "saya anda kami kita mereka dia ia beliau nya pun lah sebagai secara hingga sehingga supaya agar bahawa".split()
)
STOP_WORDS = EN_STOP | MS_STOP
_WORD = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class PageText:
    index: int  # the page's zero-based page_number
    text: str


@dataclass(frozen=True)
class Segment:
    page: int  # zero-based
    text: str
    part: int = 1  # > 1: a continuation of a page split over several chunks


@dataclass
class Chunk:
    segments: list[Segment] = field(default_factory=list)

    @property
    def pages(self) -> list[int]:
        return sorted({s.page for s in self.segments})

    @property
    def chars(self) -> int:
        return sum(len(s.text) for s in self.segments)


def _page_index(page: Mapping[str, Any]) -> int:
    number = page.get("page_number")
    return number if isinstance(number, int) else 0


def _element_line(element: Mapping[str, Any]) -> str:
    kind = element.get("type")
    if kind == "Table":
        return table_as_lines(element, " | ").strip()
    text = element_text(element).strip()
    if not text:
        return ""
    if kind == "Title":
        return "# " + " ".join(text.split())
    if kind == "Section-header":
        return "## " + " ".join(text.split())
    return text


def document_pages(job: Mapping[str, Any]) -> list[PageText]:
    """The reviewed text of every page that has some, in page order."""
    pages = []
    for page in reviewed_result(job).get("pages") or []:
        lines = [line for line in (_element_line(e) for e in page.get("elements") or []) if line]
        if lines:
            pages.append(PageText(_page_index(page), "\n".join(lines)))
    return pages


def review_elements(job: Mapping[str, Any], only_pages: set[int] | None = None) -> list[tuple[int, int, str]]:
    """(page, element index, current text) of every element OCR review may look at."""
    out = []
    for page in reviewed_result(job).get("pages") or []:
        index = _page_index(page)
        if only_pages is not None and index not in only_pages:
            continue
        for position, element in enumerate(page.get("elements") or []):
            if element.get("type") in NOT_REVIEWED:
                continue
            text = element_text(element)
            if text.strip():
                out.append((index, position, text))
    return out


def total_chars(pages: list[PageText]) -> int:
    return sum(len(p.text) for p in pages)


# ── chunking ────────────────────────────────────────────────────────────────


def split_text(text: str, limit: int) -> list[str]:
    """``text`` in parts of at most ``limit`` characters, cut at line breaks, else at spaces."""
    parts: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:
            cut = line.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            piece, line = line[:cut].rstrip(), line[cut:].lstrip()
            if current:
                parts.append(current)
                current = ""
            parts.append(piece)
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit and current:
            parts.append(current)
            current = line
        else:
            current = candidate
    if current.strip():
        parts.append(current)
    return [p for p in parts if p.strip()]


def page_parts(pages: list[PageText], limit: int) -> list[Segment]:
    """Every page as one segment, or several if it is longer than ``limit``."""
    out = []
    for page in pages:
        if len(page.text) <= limit:
            out.append(Segment(page.index, page.text))
        else:
            out.extend(Segment(page.index, part, n) for n, part in enumerate(split_text(page.text, limit), 1))
    return out


def chunk_pages(pages: list[PageText], limit: int) -> list[Chunk]:
    """Whole pages packed in order into chunks of at most ``limit`` characters."""
    chunks: list[Chunk] = []
    current = Chunk()
    for segment in page_parts(pages, limit):
        if current.segments and current.chars + len(segment.text) > limit:
            chunks.append(current)
            current = Chunk()
        current.segments.append(segment)
    if current.segments:
        chunks.append(current)
    return chunks


def render_segments(segments: list[Segment]) -> str:
    """The text the model reads: each page (part) under a ``[Page N]`` marker, N one-based."""
    blocks = []
    for segment in segments:
        marker = f"[Page {segment.page + 1}]" if segment.part == 1 else f"[Page {segment.page + 1}, continued]"
        blocks.append(f"{marker}\n{segment.text}")
    return "\n\n".join(blocks)


# ── retrieval ───────────────────────────────────────────────────────────────


def terms(text: str) -> list[str]:
    """Search terms: case-folded words without stop words; numbers kept, other 1-letter words dropped."""
    return [w for w in _WORD.findall(text.casefold()) if w not in STOP_WORDS and (len(w) > 1 or w.isdigit())]


def retrieve(pages: list[PageText], query: str, limit: int) -> list[Segment]:
    """The page parts most relevant to ``query`` (best first by distinct shared terms, then by how
    often they occur, then page order), up to ``limit`` characters; at least the best part. Returned
    in document order."""
    wanted = set(terms(query))
    parts = page_parts(pages, limit)
    scored = []
    for order, segment in enumerate(parts):
        words = terms(segment.text)
        distinct = len(wanted & set(words))
        frequency = sum(1 for w in words if w in wanted)
        scored.append((-distinct, -frequency, order, segment))
    scored.sort(key=lambda item: item[:3])
    chosen: list[tuple[int, Segment]] = []
    used = 0
    for _d, _f, order, segment in scored:
        if chosen and used + len(segment.text) > limit:
            continue
        chosen.append((order, segment))
        used += len(segment.text)
    return [segment for _order, segment in sorted(chosen, key=lambda item: item[0])]


# ── language and verification ───────────────────────────────────────────────


def detect_language(text: str) -> str:
    """"en", "ms" or "other", from counts of each language's stop words."""
    words = _WORD.findall(text.casefold())
    en = sum(1 for w in words if w in EN_STOP)
    ms = sum(1 for w in words if w in MS_STOP)
    if max(en, ms) < max(3, len(words) * 0.05) or en == ms:
        return "other"
    return "en" if en > ms else "ms"


def normalise(text: str) -> str:
    return " ".join(str(text).casefold().split())


def excerpt_on_page(excerpt: str, page_text: str | None) -> bool:
    quoted = normalise(excerpt)
    return bool(quoted) and page_text is not None and quoted in normalise(page_text)
