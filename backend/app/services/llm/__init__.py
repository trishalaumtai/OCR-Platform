"""AI assistant adapters. ``build_llm_client`` picks one from the settings, like ``build_ocr_client``.

    LLM_ENABLED=false -> None (assistant disabled)
    LLM_ENABLED=true  -> OllamaLlmClient (LLM_BASE_URL, LLM_MODEL)

There is no stand-in: if the model server fails, the user sees that the assistant is unavailable.
"""

from __future__ import annotations

from ...config import Settings
from .base import LlmClient


def build_llm_client(settings: Settings) -> LlmClient | None:
    if settings.llm_mode == "disabled":
        return None
    from .ollama_llm import OllamaLlmClient

    return OllamaLlmClient(settings)
