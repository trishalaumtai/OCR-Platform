"""AI assistant adapters. ``build_llm_client`` picks one from the settings, like ``build_ocr_client``.

    LLM_ENABLED=false                    -> None (assistant disabled)
    LLM_ENABLED=true, LLM_MOCK_MODE=true -> MockLlmClient (canned replies, no network)
    LLM_ENABLED=true, LLM_MOCK_MODE=false -> OllamaLlmClient (LLM_BASE_URL, LLM_MODEL)

These settings are independent of OCR_MOCK_MODE.
"""

from __future__ import annotations

from ...config import Settings
from .base import LlmClient


def build_llm_client(settings: Settings) -> LlmClient | None:
    if settings.llm_mode == "disabled":
        return None
    if settings.llm_mode == "mock":
        from .mock_llm import MockLlmClient

        return MockLlmClient()
    from .ollama_llm import OllamaLlmClient

    return OllamaLlmClient(settings)
