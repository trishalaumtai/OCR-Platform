"""One error type and one JSON error shape for the whole platform API.

Every error the frontend receives looks like:

    {"error": {"code": "unsupported_file_type", "message": "...", "simulated": false}}

``code`` is stable and machine-readable; ``message`` is written for a person.
``simulated`` is true only for failures produced by mock mode.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


log = logging.getLogger(__name__)


class PlatformError(Exception):
    def __init__(self, status_code: int, code: str, message: str, *, simulated: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.simulated = simulated


def _error_body(code: str, message: str, simulated: bool = False) -> dict:
    return {"error": {"code": code, "message": message, "simulated": simulated}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(PlatformError)
    async def _platform_error(request: Request, exc: PlatformError) -> JSONResponse:
        # Technical context goes to the server log; the user only sees ``message``.
        log.info(
            "request failed",
            extra={"path": request.url.path, "status": exc.status_code, "code": exc.code, "simulated": exc.simulated},
        )
        return JSONResponse(status_code=exc.status_code, content=_error_body(exc.code, exc.message, exc.simulated))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Summarise FastAPI's detailed error list into one readable sentence.
        parts = []
        for err in exc.errors():
            field = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query"))
            parts.append(f"{field}: {err.get('msg')}" if field else str(err.get("msg")))
        return JSONResponse(status_code=422, content=_error_body("invalid_request", "; ".join(parts) or "Invalid request"))

    @app.exception_handler(Exception)
    async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Never send a stack trace to the browser; log it for developers instead.
        log.exception("unexpected error", extra={"path": request.url.path})
        return JSONResponse(
            status_code=500,
            content=_error_body("internal_error", "Something went wrong on the server. Please try again."),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_error_body("http_error", str(exc.detail)))
