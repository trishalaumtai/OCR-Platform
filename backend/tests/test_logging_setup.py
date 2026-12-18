"""The log format: a time on every line and the ``extra`` fields, and the model timings."""

from __future__ import annotations

import asyncio
import logging
import re

import httpx

from app.logging_setup import PlatformFormatter, configure_logging
from app.services.llm.base import LlmMessage
from app.services.llm.ollama_llm import OllamaLlmClient

from .conftest import make_settings


def record(message: str, **extra) -> logging.LogRecord:  # noqa: ANN003
    rec = logging.LogRecord("app.test", logging.INFO, __file__, 1, message, (), None)
    for key, value in extra.items():
        setattr(rec, key, value)
    return rec


def test_lines_have_a_time_and_the_extra_fields():
    line = PlatformFormatter().format(record("llm reply", model="m", seconds=1.25))
    assert re.match(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d INFO app\.test: llm reply model=m seconds=1\.25$", line)


def test_a_line_without_extra_fields_ends_with_the_message():
    assert PlatformFormatter().format(record("platform started")).endswith("app.test: platform started")


def test_setup_is_done_once():
    configure_logging()
    configure_logging()
    marked = [h for h in logging.getLogger("app").handlers if getattr(h, "_platform_log_handler", False)]
    assert len(marked) == 1
    assert logging.getLogger("app").isEnabledFor(logging.INFO)


def test_a_reply_logs_the_model_timings(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "message": {"content": "ready"}, "load_duration": 5_300_000_000,
            "prompt_eval_count": 12, "eval_count": 3, "eval_duration": 10_000_000,
        })

    client = OllamaLlmClient(make_settings(llm_enabled=True), transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.INFO, logger="app"):
        assert asyncio.run(client.chat([LlmMessage("user", "hello")])) == "ready"
    rec = next(r for r in caplog.records if r.getMessage() == "llm reply")
    assert (rec.load_seconds, rec.prompt_tokens, rec.output_tokens, rec.output_seconds) == (5.3, 12, 3, 0.01)
    assert rec.structured is False
    # Numbers and names only: the question and the answer are not in the log.
    assert "hello" not in PlatformFormatter().format(rec) and "ready" not in PlatformFormatter().format(rec)
