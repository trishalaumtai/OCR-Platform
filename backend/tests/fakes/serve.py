"""Serve the fake OCR service and the fake Ollama server over HTTP (test-only; for walkthroughs).

Run from backend/:

    python -m tests.fakes.serve --ocr-port 8088 --llm-port 11435 [--api-key KEY]

Then point the platform at them (backend/.env):

    OCR_SERVICE_URL=http://127.0.0.1:8088      (OCR_SERVICE_API_KEY=KEY if --api-key was given)
    LLM_ENABLED=true
    LLM_BASE_URL=http://127.0.0.1:11435
    LLM_MODEL=fake-model:latest

The uploaded file name picks the OCR result (see tests/fakes/ocr_service.py: KEYWORDS), e.g.
``report-table.pdf``, ``scan-pictures.png``, ``x-failure.pdf``, ``long_document.pdf``.
"""

from __future__ import annotations

import argparse
import asyncio

import uvicorn

from .ocr_service import KEYWORDS, FakeOcrService
from .ollama import FAKE_MODEL, FakeOllama


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Fake OCR service and fake Ollama server (tests only)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--ocr-port", type=int, default=8088)
    parser.add_argument("--llm-port", type=int, default=11435)
    parser.add_argument("--api-key", default=None, help="require this Bearer key (OCR service and model server)")
    parser.add_argument("--ocr-delay", type=float, default=0.8, help="seconds before POST /ocr answers")
    parser.add_argument("--job-seconds", type=float, default=4.0, help="long_document job: seconds from queued to done")
    parser.add_argument("--model", action="append", default=None, help=f"installed model name (default {FAKE_MODEL})")
    args = parser.parse_args(argv)

    ocr = FakeOcrService(api_key=args.api_key, delay_seconds=args.ocr_delay, job_seconds=args.job_seconds)
    llm = FakeOllama(models=args.model or [FAKE_MODEL], api_key=args.api_key)

    servers = [
        uvicorn.Server(uvicorn.Config(ocr.app, host=args.host, port=args.ocr_port, log_level="info")),
        uvicorn.Server(uvicorn.Config(llm.app, host=args.host, port=args.llm_port, log_level="info")),
    ]
    print(f"Fake OCR service: http://{args.host}:{args.ocr_port}  (file-name keywords: "
          + ", ".join(f"{k}->{s}" for k, s in KEYWORDS) + "; anything else -> standard)")
    print(f"Fake Ollama:      http://{args.host}:{args.llm_port}  (models: {', '.join(llm.models)})")

    async def run() -> None:
        await asyncio.gather(*(server.serve() for server in servers))

    asyncio.run(run())


if __name__ == "__main__":
    main()
