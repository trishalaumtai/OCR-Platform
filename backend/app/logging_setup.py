"""How the platform's log lines look: a time on every line, and the fields each call passes in
``extra`` written out as ``key=value``.

Those fields are ids, counts, durations, model names and error type names only. Never pass document
text, filenames, prompts, answers or credentials in ``extra``: they would end up in the log.

Without this the app's own loggers had no handler: only warnings reached the log (through Python's
last-resort handler, without a time or any field), and info lines such as "llm reply" were lost.
uvicorn's own lines (one per request) get the time too, when uvicorn is what runs the app.
"""

from __future__ import annotations

import logging

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_MARK = "_platform_log_handler"

# Attributes every LogRecord has: anything else on a record came from ``extra``.
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {
    "message",
    "asctime",
    "fields",
    "color_message",  # uvicorn adds a coloured copy of the message
    "taskName",
}


class PlatformFormatter(logging.Formatter):
    """``2026-12-18 10:33:22 INFO app.services.llm.ollama_llm: llm reply model=… seconds=1.2``."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s%(fields)s", DATE_FORMAT)

    def format(self, record: logging.LogRecord) -> str:
        extras = {k: v for k, v in vars(record).items() if k not in _STANDARD and not k.startswith("_")}
        record.fields = "".join(f" {key}={value}" for key, value in extras.items())
        return super().format(record)


def configure_logging() -> None:
    """Attach the platform format to the ``app`` loggers (once) and time-stamp uvicorn's lines."""
    app_log = logging.getLogger("app")
    if not any(getattr(handler, _MARK, False) for handler in app_log.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(PlatformFormatter())
        setattr(handler, _MARK, True)
        app_log.addHandler(handler)
        app_log.setLevel(logging.INFO)

    # uvicorn sets up its loggers before it loads the app; add the time to their format.
    try:
        from uvicorn.logging import AccessFormatter, DefaultFormatter
    except ImportError:  # pragma: no cover - uvicorn is a dependency
        return
    for name, formatter in (
        ("uvicorn.access", AccessFormatter(
            '%(asctime)s %(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
            DATE_FORMAT, use_colors=False,
        )),
        ("uvicorn.error", DefaultFormatter("%(asctime)s %(levelprefix)s %(message)s", DATE_FORMAT, use_colors=False)),
    ):
        for handler in logging.getLogger(name).handlers:
            handler.setFormatter(formatter)
