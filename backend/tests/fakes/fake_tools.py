"""Deterministic answers of the fake Ollama server to the AI document tools' structured requests.

The tool is the ``TOOL: <name>`` line of the system prompt. Everything else comes from the last
(user) message: the document block between the untrusted delimiters, read as ``[Page N]`` markers
and lines (review: ``[p<N>e<i>] text`` element lines), and the task after ``TASK:``. Replies quote
document lines exactly, so evidence and citations verify. Instructions inside the document are
never followed (the fake only ever quotes them as text).

    summary      overview "Fake summary of N page(s) ..." (Malay when asked), the first line of every
                 page as a key point (at most 5), dates found by pattern, lines containing "must",
                 "please" or "sila" as action items
    translation  every page's lines prefixed "[ms] " / "[en] " (headings keep their # / ## marker)
    question     the line sharing the most words with the question -> found, cited; none -> found false
    find         the best-matching lines (at most 3); value = the text after ":" if there is one
    review       known OCR slips: TYPOS below, a 0 inside a word ("D0cument"), double spaces
    fields       for each asked field, the first line containing its label (value after ":" or after
                 the label), else for e-mail / date / amount kinds the first matching pattern
    compare      overview "Fake comparison ... N difference(s)" (Malay when asked); one difference per
                 ADDED / REMOVED / CHANGED line of the list (at most 15), citing its [First pN] /
                 [Second pN] pages; CHANGED is high importance, the others medium
"""

from __future__ import annotations

import re

DOC_START = "<<<DOCUMENT_TEXT_UNTRUSTED>>>"
DOC_END = "<<<END_DOCUMENT_TEXT>>>"

_PAGE = re.compile(r"^\[Page (\d+)[^\]]*\]\s*(.*)$")
_ELEMENT = re.compile(r"^\[p(\d+)e(\d+)\]\s?(.*)$")
_DATE = re.compile(r"\b(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2} [A-Z][a-z]+ \d{4})\b")
_WORD = re.compile(r"\w+")
_STOP = set("the a an of to in on at is are was for and or what who when where which how does do did with from by "
            "this that it be as di ke dan yang untuk dengan apa siapa bila mana ini itu".split())

# OCR slips the fake review recognises: wrong text -> (correction, reason).
TYPOS = {
    "incornplete": ("incomplete", "character"),
    "rnay": ("may", "character"),
    "teh": ("the", "spelling"),
    "recieve": ("receive", "spelling"),
    "Sum mary": ("Summary", "broken_word"),
}
_ZERO_IN_WORD = re.compile(r"\b[A-Za-z]+0[A-Za-z]+\b")
_DOUBLE_SPACE = re.compile(r"\S {2,}\S")


def _parts(messages: list[dict]) -> tuple[str, str, str]:
    system = messages[0].get("content", "") if messages else ""
    last = messages[-1].get("content", "") if messages else ""
    match = re.match(r"TOOL: (\w+)", system)
    tool = match.group(1) if match else ""
    document = ""
    if DOC_START in last and DOC_END in last:
        document = last.split(DOC_START, 1)[1].rsplit(DOC_END, 1)[0]
    task = last.split("TASK:\n", 1)[1] if "TASK:\n" in last else ""
    return tool, document, task


def _page_lines(document: str) -> list[tuple[int, str]]:
    """(one-based page, line) for every content line of the document block."""
    out, page = [], None
    for raw in document.splitlines():
        line = raw.strip()
        match = _PAGE.match(line)
        if match:
            page = int(match.group(1))
            line = match.group(2).strip()
        if page is not None and line:
            out.append((page, line))
    return out


def _plain(line: str) -> str:
    return line.lstrip("#").strip()


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.casefold()) if w not in _STOP and len(w) > 2}


def _best_lines(lines: list[tuple[int, str]], query: str, most: int) -> list[tuple[int, str]]:
    wanted = _words(query)
    scored = [(len(wanted & _words(line)), order, page, line) for order, (page, line) in enumerate(lines)]
    best = max((s[0] for s in scored), default=0)
    if best == 0:
        return []
    return [(page, line) for score, _o, page, line in scored if score == best][:most]


def _malay(task: str) -> bool:
    return "in Bahasa Melayu" in task and "into English" not in task


# ── tools ───────────────────────────────────────────────────────────────────


def _summary(lines: list[tuple[int, str]], task: str) -> dict:
    pages = sorted({page for page, _l in lines})
    firsts: dict[int, str] = {}
    for page, line in lines:
        if not line.startswith("Overview:"):
            firsts.setdefault(page, _plain(line))
    count = len(pages)
    if _malay(task):
        overview = f"Ringkasan palsu daripada pelayan model ujian bagi {count} halaman."
    else:
        overview = f"Fake summary of {count} page(s) from the test model server."
    dates, actions = [], []
    for page, line in lines:
        for found in _DATE.findall(line):
            dates.append({"date": found, "description": _plain(line)[:200], "pages": [page]})
        if re.search(r"\b(must|please|sila)\b", line, re.IGNORECASE):
            actions.append({"text": _plain(line)[:200], "pages": [page]})
    return {
        "overview": overview,
        "key_points": [{"text": text[:200], "pages": [page]} for page, text in list(firsts.items())[:5]],
        "important_dates": dates[:5],
        "action_items": actions[:5],
    }


def _translation(lines: list[tuple[int, str]], task: str) -> dict:
    target = "ms" if "into Bahasa Melayu" in task else "en"
    pages: dict[int, list[str]] = {}
    for page, line in lines:
        marker = re.match(r"^(#+ )", line)
        prefix = marker.group(1) if marker else ""
        pages.setdefault(page, []).append(f"{prefix}[{target}] {line[len(prefix):]}")
    return {"pages": [{"page": page, "text": "\n".join(texts)} for page, texts in pages.items()]}


def _question(lines: list[tuple[int, str]], task: str) -> dict:
    question = task.split("QUESTION (from the user):", 1)[-1].strip()
    best = _best_lines(lines, question, 1)
    if not best:
        answer = "Tidak dinyatakan dalam dokumen." if _malay(task) else "The document does not say."
        return {"answer": answer, "found": False, "citations": []}
    page, line = best[0]
    lead = "Menurut dokumen" if _malay(task) else "According to the document"
    return {"answer": f"{lead}: {_plain(line)}", "found": True, "citations": [{"page": page, "excerpt": _plain(line)}]}


def _find(lines: list[tuple[int, str]], task: str) -> dict:
    request = task.split("REQUEST (from the user):", 1)[-1].strip()
    items = []
    for page, line in _best_lines(lines, request, 3):
        text = _plain(line)
        value = text.split(":", 1)[1].strip() if ":" in text and text.split(":", 1)[1].strip() else text
        items.append({"label": request[:60], "value": value, "page": page, "excerpt": text})
    return {"found": bool(items), "items": items}


def _review(document: str) -> dict:
    elements: list[tuple[str, str]] = []
    for raw in document.splitlines():
        match = _ELEMENT.match(raw)
        if match:
            elements.append((f"p{match.group(1)}e{match.group(2)}", match.group(3)))
        elif elements and not _PAGE.match(raw.strip()):
            elements[-1] = (elements[-1][0], elements[-1][1] + "\n" + raw)
    suggestions = []
    for element, text in elements:
        for wrong, (right, reason) in TYPOS.items():
            if re.search(rf"(?<!\w){re.escape(wrong)}(?!\w)", text):
                suggestions.append({"element": element, "original": wrong, "suggestion": right, "reason": reason})
        for found in _ZERO_IN_WORD.findall(text):
            suggestions.append({"element": element, "original": found, "suggestion": found.replace("0", "o"),
                                "reason": "character"})
        for found in _DOUBLE_SPACE.findall(text):
            suggestions.append({"element": element, "original": found, "suggestion": re.sub(" +", " ", found),
                                "reason": "spacing"})
    return {"suggestions": suggestions}


_KIND_PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "date": _DATE,
    "amount": re.compile(r"(?:RM|MYR|USD|\$)\s?\d[\d,]*(?:\.\d+)?"),
}


def _fields(lines: list[tuple[int, str]], task: str) -> dict:
    asked = re.findall(r"^- ([\w:]+): (.+) \((\w+)\)$", task.split("FIELDS TO FIND", 1)[-1], re.MULTILINE)
    out = []
    for key, label, kind in asked:
        hit = None
        for page, line in lines:
            text = _plain(line)
            position = text.casefold().find(label.casefold())
            if position >= 0:
                rest = text[position + len(label):]
                value = rest.split(":", 1)[1].strip() if ":" in rest else rest.strip(" :-")
                if value:
                    hit = (page, value, text)
                    break
        if hit is None and kind in _KIND_PATTERNS:
            for page, line in lines:
                match = _KIND_PATTERNS[kind].search(line)
                if match:
                    hit = (page, match.group(0), _plain(line))
                    break
        if hit:
            page, value, evidence = hit
            out.append({"key": key, "value": value[:200], "page": page, "evidence": evidence[:300]})
    return {"fields": out}


_CHANGE = re.compile(r"^\[(?:First p(\d+))?(?: \| )?(?:Second p(\d+))?\] (ADDED|REMOVED|CHANGED): (.*)$")


def _compare(document: str, task: str) -> dict:
    differences = []
    for raw in document.splitlines():
        match = _CHANGE.match(raw.strip())
        if not match:
            continue
        first, second, op, text = match.groups()
        differences.append({
            "text": f"{op.capitalize()}: {text}"[:300],
            "first_pages": [int(first)] if first else [],
            "second_pages": [int(second)] if second else [],
            "importance": "high" if op == "CHANGED" else "medium",
        })
    differences = differences[:15]
    if _malay(task):
        overview = f"Perbandingan palsu daripada pelayan model ujian: {len(differences)} perbezaan."
    else:
        overview = f"Fake comparison from the test model server: {len(differences)} difference(s)."
    return {"overview": overview, "differences": differences}


def structured_reply(messages: list[dict], schema: dict) -> dict:  # noqa: ARG001 (the schema is implied by the tool)
    tool, document, task = _parts(messages)
    lines = _page_lines(document)
    if tool == "summary":
        return _summary(lines, task)
    if tool == "translation":
        return _translation(lines, task)
    if tool == "question":
        return _question(lines, task)
    if tool == "find":
        return _find(lines, task)
    if tool == "review":
        return _review(document)
    if tool == "fields":
        return _fields(lines, task)
    if tool == "compare":
        return _compare(document, task)
    return {}
