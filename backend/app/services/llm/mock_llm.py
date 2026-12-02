"""LLM mock mode: canned replies with no network, for development without a model server.

Replies say plainly that they are mock answers, in the language the prompt asks for, and report
whether document text reached the prompt, so the UI and tests can exercise the whole flow.
"""

from __future__ import annotations

from .base import LlmAvailability, LlmMessage
from .prompt import DOC_START

REPLIES = {
    "en": (
        "This is a mock reply: the AI assistant is running in LLM mock mode, so no language model "
        "was used. {doc}"
    ),
    "ms": (
        "Ini jawapan olok-olok: pembantu AI sedang berjalan dalam mod LLM olok-olok, jadi tiada "
        "model bahasa digunakan. {doc}"
    ),
}
DOC_NOTE = {
    "en": ("Document text was included with your question.", "No document text was shared."),
    "ms": ("Teks dokumen disertakan bersama soalan anda.", "Tiada teks dokumen dikongsi."),
}


class MockLlmClient:
    provider = "mock"
    model: str | None = None
    mock = True

    async def chat(self, messages: list[LlmMessage]) -> str:
        last = messages[-1].content
        language = "ms" if last.rstrip().endswith("Answer in Bahasa Melayu.") else "en"
        included, absent = DOC_NOTE[language]
        return REPLIES[language].format(doc=included if DOC_START in last else absent)

    async def availability(self) -> LlmAvailability:
        return LlmAvailability(available=True)
