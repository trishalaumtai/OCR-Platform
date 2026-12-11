"""A fake Ollama server (test-only) implementing what ``OllamaLlmClient`` calls.

    GET  /api/tags   the installed models
    POST /api/chat   a deterministic reply (non-streaming)

The reply says it comes from the fake, answers in the language the prompt asks for, and says
whether document text reached the prompt, so tests and walkthroughs can check the whole flow.
A model that is not installed answers 404, as Ollama does. With an ``api_key`` both endpoints need
``Authorization: Bearer <key>`` (as behind an authenticating proxy).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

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
            return JSONResponse(
                {
                    "model": model,
                    "message": {"role": "assistant", "content": fake_reply(payload.get("messages") or [])},
                    "done": True,
                }
            )

        return app
