"""One error type and one JSON error shape for the whole platform API.

Every error the frontend receives looks like:

    {"error": {"code": "unsupported_file_type", "message": "...", "simulated": false}}

``code`` is stable and machine-readable; ``message`` is written for a person.
``simulated`` is true only for failures produced by mock mode.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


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
    async def _platform_error(_: Request, exc: PlatformError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_error_body(exc.code, exc.message, exc.simulated))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Summarise FastAPI's detailed error list into one readable sentence.
        parts = []
        for err in exc.errors():
            field = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query"))
            parts.append(f"{field}: {err.get('msg')}" if field else str(err.get("msg")))
        return JSONResponse(status_code=422, content=_error_body("invalid_request", "; ".join(parts) or "Invalid request"))

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_error_body("http_error", str(exc.detail)))
