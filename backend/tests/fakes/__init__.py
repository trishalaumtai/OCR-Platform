"""Test-only stand-ins for the external services the platform talks to.

``ocr_service.FakeOcrService``  the OCR service's HTTP API (POST /ocr, GET /ocr/jobs/{id}, GET /media/..., GET /health)
``ollama.FakeOllama``           Ollama's chat API (GET /api/tags, POST /api/chat)

Both are small FastAPI apps. The tests call them in-process through ``httpx.ASGITransport`` with the
platform's real ``LiveOcrClient`` and ``OllamaLlmClient`` (see tests/conftest.py); for browser
walkthroughs they can be served over HTTP:

    python -m tests.fakes.serve --ocr-port 8088 --llm-port 11435     (from backend/)

Nothing here is imported by the application: the app only ever talks to real services.
"""

from .ocr_service import FakeOcrService, scenario_for_filename
from .ollama import FAKE_MODEL, FakeOllama

__all__ = ["FAKE_MODEL", "FakeOcrService", "FakeOllama", "scenario_for_filename"]
