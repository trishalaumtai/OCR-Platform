"""Live LLM adapter for Ollama's native chat API (``POST /api/chat``, ``GET /api/tags``).

Chosen over Ollama's OpenAI-compatible endpoint because it lets us turn off the model's "thinking"
output (``think: false``) and check that the configured model is installed, using the httpx
dependency the OCR adapter already has. Another server type would be a new adapter behind the same
``LlmClient`` interface.

Every failure becomes an ``LlmError`` with a stable code. There is never a fallback to made-up replies.
Prompts and document text are not logged.
"""

from __future__ import annotations

import logging
import re
import time

import httpx

from ...config import Settings
from .base import LlmAvailability, LlmError, LlmMessage

log = logging.getLogger(__name__)

# Reasoning models (Qwen3, Gemma 4) may still emit an empty or partial reasoning block; never show it to users.
def _timings(data: object) -> dict:
    """Ollama's own timings for a reply (numbers only): how long the model took to load, how many
    tokens it read and wrote, and how long writing took. What is left of the total was waiting."""
    if not isinstance(data, dict):
        return {}

    def secs(key: str) -> float | None:
        value = data.get(key)
        return round(value / 1e9, 2) if isinstance(value, (int, float)) else None

    found = {
        "load_seconds": secs("load_duration"),
        "prompt_tokens": data.get("prompt_eval_count"),
        "output_tokens": data.get("eval_count"),
        "output_seconds": secs("eval_duration"),
    }
    return {key: value for key, value in found.items() if isinstance(value, (int, float))}


_THINK_BLOCK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL)

UNREACHABLE = LlmError(503, "assistant_unreachable", "The AI assistant is currently unavailable.")
NOT_CONFIGURED = LlmError(503, "assistant_not_configured", "The AI assistant has no model configured.")


def _model_missing(model: str) -> LlmError:
    return LlmError(503, "assistant_model_missing", f"The AI model '{model}' is not installed on the model server.")


class OllamaLlmClient:
    provider = "ollama"

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.model: str | None = settings.llm_model or None
        self._base_url = settings.llm_base_url
        self._timeout = settings.llm_timeout_seconds
        self._transport = transport  # tests pass a fake server's transport
        key = settings.llm_api_key.get_secret_value().strip()
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url, timeout=timeout, headers=self._headers, transport=self._transport
        )

    async def chat(self, messages: list[LlmMessage], *, json_schema: dict | None = None) -> str:
        if not self.model:
            raise NOT_CONFIGURED
        payload: dict = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "think": False,
            # Structured output (the AI document tools) is kept close to deterministic.
            "options": {"temperature": 0.3 if json_schema is None else 0.1, "num_ctx": 8192},
        }
        if json_schema is not None:
            payload["format"] = json_schema  # Ollama structured outputs
        started = time.monotonic()
        try:
            async with self._client(self._timeout) as client:
                response = await client.post("/api/chat", json=payload)
        except httpx.TimeoutException:
            log.warning(
                "llm timeout",
                extra={
                    "model": self.model,
                    "timeout": self._timeout,
                    "seconds": round(time.monotonic() - started, 1),
                    "structured": json_schema is not None,
                },
            )
            raise LlmError(504, "assistant_timeout", "The AI assistant took too long to answer.") from None
        except httpx.HTTPError as exc:
            log.warning("llm unreachable", extra={"model": self.model, "error": type(exc).__name__})
            raise UNREACHABLE from None

        if response.status_code == 404:
            raise _model_missing(self.model)
        if response.status_code != 200:
            log.warning("llm error status", extra={"model": self.model, "status": response.status_code})
            raise LlmError(502, "assistant_failed", "The AI assistant could not answer. Please try again.")
        try:
            data = response.json()
            content = data["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content is not text")
        except (ValueError, KeyError, TypeError):
            log.warning("llm malformed response", extra={"model": self.model})
            raise LlmError(502, "assistant_invalid_response", "The AI assistant gave an unreadable answer.") from None

        reply = _THINK_BLOCK.sub("", content).strip()
        if not reply:
            raise LlmError(502, "assistant_invalid_response", "The AI assistant gave an empty answer.")
        log.info("llm reply", extra={"model": self.model, "seconds": round(time.monotonic() - started, 2),
                                     "structured": json_schema is not None, **_timings(data)})
        return reply

    async def availability(self) -> LlmAvailability:
        if not self.model:
            return LlmAvailability(False, NOT_CONFIGURED.code)
        try:
            async with self._client(min(self._timeout, 5)) as client:
                response = await client.get("/api/tags")
            response.raise_for_status()
            names = {m.get("name") for m in response.json().get("models", [])}
        except (httpx.HTTPError, ValueError, AttributeError):
            return LlmAvailability(False, UNREACHABLE.code)
        # "qwen3" and "qwen3:latest" are the same model to Ollama.
        wanted = {self.model, f"{self.model}:latest"} if ":" not in self.model else {self.model}
        if not names & wanted:
            return LlmAvailability(False, "assistant_model_missing")
        return LlmAvailability(True)
