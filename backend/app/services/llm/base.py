"""The interface every LLM adapter implements, and the one error type they raise.

Adapters only turn a list of chat messages into a reply. They have no tools, no function calling and
no access to files or the network beyond their own model server.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class LlmMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class LlmAvailability:
    available: bool
    # Error code when not available (same codes as LlmError), else None.
    reason: str | None = None


class LlmError(Exception):
    """A failure the user should see as "the assistant is unavailable", with a stable code.

    ``message`` is English and safe to show; the frontend translates by ``code``.
    """

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class LlmClient(Protocol):
    provider: str
    model: str | None

    async def chat(self, messages: list[LlmMessage], *, json_schema: dict | None = None) -> str:
        """Return the assistant's reply text. Raises LlmError.

        With ``json_schema`` the model is asked for JSON matching that schema (structured output);
        the reply is still returned as text and the caller validates it."""
        ...

    async def availability(self) -> LlmAvailability:
        """Cheap check that the model can answer (server reachable, model installed)."""
        ...
