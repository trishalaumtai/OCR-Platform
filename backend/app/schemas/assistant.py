"""API shapes for the AI assistant (``/api/assistant/*``).

The browser sends only the conversation and, if the user opted in, document text. It can never
choose the model, the model server, credentials or the system prompt: unknown fields are rejected
(``extra="forbid"``). The hard caps below stop oversized requests early; the configurable limits
(``LLM_MAX_*``) are applied in ``services/llm/prompt.py``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Language = Literal["en", "ms"]
LlmMode = Literal["disabled", "mock", "live"]

# Absolute ceilings, whatever the configuration says. Anything larger is rejected with 422.
HARD_MAX_MESSAGE_CHARS = 8_000
HARD_MAX_HISTORY = 50
HARD_MAX_CONTEXT_CHARS = 200_000


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # "system" is deliberately not allowed: only the backend writes system instructions.
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=HARD_MAX_MESSAGE_CHARS)


class AssistantChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=HARD_MAX_MESSAGE_CHARS)
    language: Language = "en"
    history: list[ChatMessage] = Field(default_factory=list, max_length=HARD_MAX_HISTORY)
    # Document text is used only when the user ticked the consent box AND sent some text.
    include_document_context: bool = False
    document_context: str | None = Field(default=None, max_length=HARD_MAX_CONTEXT_CHARS)
    # True when the text is predefined mock OCR data, not a recognition of the user's document.
    document_is_simulated: bool = False

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be empty")
        return value.strip()


class AssistantChatResponse(BaseModel):
    reply: str
    language: Language
    mode: LlmMode
    provider: str
    model: str | None
    # True when the reply is canned text from LLM mock mode.
    mock: bool
    document_context_used: bool
    # True when the document text was longer than LLM_MAX_CONTEXT_CHARS and was cut.
    document_context_truncated: bool


class AssistantStatus(BaseModel):
    enabled: bool
    available: bool
    mode: LlmMode
    provider: str
    model: str | None
    mock: bool
    # Machine-readable reason when not available, e.g. "assistant_unreachable". Never a URL or key.
    reason: str | None = None
    max_message_chars: int
    max_context_chars: int
    # Where shared text goes, for the consent wording: "mock" (nowhere: canned replies),
    # "platform_server" (LLM_BASE_URL is this machine) or "other_server" (another machine set up by
    # the administrator). Never the URL itself.
    model_location: Literal["mock", "platform_server", "other_server"]
