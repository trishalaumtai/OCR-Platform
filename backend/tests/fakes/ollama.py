"""A fake Ollama server (test-only) implementing what ``OllamaLlmClient`` calls.

    GET  /api/tags   the installed models
    POST /api/chat   a deterministic reply (non-streaming)

Chat (no ``format``): the reply says it comes from the fake, answers in the language the prompt asks
for, and says whether document text reached the prompt, so tests and walkthroughs can check the
whole flow.

Structured requests (``format`` = a JSON schema, the AI document tools): the fake reads the
``TOOL: <name>`` line of the system prompt and answers with deterministic, schema-valid JSON built
from the lines of the document block, quoting real lines so evidence and citations verify (see
``tests/fakes/fake_tools.py``). Tests can queue raw replies (``json_replies``, e.g. invalid JSON)
and slow every reply down (``delay_seconds``).
A model that is not installed answers 404, as Ollama does. With an ``api_key`` both endpoints need
``Authorization: Bearer <key>`` (as behind an authenticating proxy).
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from .fake_tools import structured_reply

FAKE_MODEL = "fake-model:latest"

# The prompt's untrusted-document delimiter (app/services/llm/prompt.py: DOC_START).
DOC_START = "<<<DOCUMENT_TEXT_UNTRUSTED>>>"

REPLIES = {
    "en": "Fake assistant reply from the test model server. {doc}",
    "ms": "Jawapan pembantu palsu daripada pelayan model ujian. {doc}",
}
DOC_NOTE = {
    "en": ("Document text was included with your question.", "No document text was shared."),
    "ms": ("Teks dokumen disertakan bersama soalan anda.", "Tiada teks dokumen dikongsi."),
}


def fake_reply(messages: list[dict]) -> str:
    last = messages[-1]["content"] if messages else ""
    language = "ms" if last.rstrip().endswith("Answer in Bahasa Melayu.") else "en"
    included, absent = DOC_NOTE[language]
    return REPLIES[language].format(doc=included if DOC_START in last else absent)


@dataclass
class FakeOllama:
    """The fake model server's state and its FastAPI app (``.app``)."""

    models: list[str] = field(default_factory=lambda: [FAKE_MODEL])
    api_key: str | None = None
    chats: list[dict] = field(default_factory=list)  # every /api/chat payload received
    # Replies used (first in, first out) for structured requests instead of the generated JSON.
    json_replies: list[str] = field(default_factory=list)
    delay_seconds: float = 0.0  # waited before every /api/chat answer

    def __post_init__(self) -> None:
        self.app = self._build_app()

    def _installed(self, name: str) -> bool:
        return name in self.models or f"{name}:latest" in self.models

    def _unauthorized(self, request: Request) -> JSONResponse | None:
        if self.api_key and request.headers.get("authorization") != f"Bearer {self.api_key}":
            return JSONResponse(status_code=401, content={"error": "unauthorized"})
        return None

    def _build_app(self) -> FastAPI:
        app = FastAPI(title="Fake Ollama (tests only)")

        @app.get("/api/tags")
        async def tags(request: Request) -> Response:
            if denied := self._unauthorized(request):
                return denied
            return JSONResponse({"models": [{"name": name, "model": name} for name in self.models]})

        @app.post("/api/chat")
        async def chat(request: Request) -> Response:
            if denied := self._unauthorized(request):
                return denied
            payload = await request.json()
            self.chats.append(payload)
            model = payload.get("model", "")
            if not self._installed(model):
                return JSONResponse(status_code=404, content={"error": f"model '{model}' not found"})
            if self.delay_seconds:
                await asyncio.sleep(self.delay_seconds)
            messages = payload.get("messages") or []
            if payload.get("format") is not None:
                if self.json_replies:
                    content = self.json_replies.pop(0)
                else:
                    content = json.dumps(structured_reply(messages, payload["format"]), ensure_ascii=False)
            else:
                content = fake_reply(messages)
            return JSONResponse({"model": model, "message": {"role": "assistant", "content": content}, "done": True})

        return app
