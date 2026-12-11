"""Rate limits, the daily page quota, queue and batch limits, in one place (docs/ACCESS_CONTROL.md).

Every upload goes through ``UploadGate`` (simultaneous uploads per user), ``admit_ocr_submission``
(rate limits) and ``AccountStore.reserve`` (quota, queue length, batch totals; see routes/ocr.py)
before it is queued. Concurrency caps (per user and global) are applied later, by the dispatcher
(services/dispatcher.py), which only starts a queued job when a slot is free. ``refusal`` turns a
refused reservation or retry into the error the user sees. Quota, queue and slot state lives in
PostgreSQL (storage/accounts.py), so it survives restarts.
"""

from __future__ import annotations

import json
import math

from fastapi import Request

from ..config import Settings
from ..errors import PlatformError
from ..storage.accounts import AccountStore, Limits, Reservation, hash_token, next_utc_midnight, utc_iso
from .file_service import too_large
from .identity import client_ip

WINDOW_SECONDS = 60.0


def _too_many(code: str, message: str, retry_after: float, details: dict | None = None) -> PlatformError:
    seconds = max(1, math.ceil(retry_after))
    return PlatformError(
        429, code, message, details={**(details or {}), "retry_after_seconds": seconds}, headers={"Retry-After": str(seconds)}
    )


async def admit_ocr_submission(request: Request, user: dict, accounts: AccountStore, settings: Settings) -> None:
    """Per-IP, then per-user submission rate limits (sliding one-minute windows)."""
    ip = client_ip(request, settings)
    wait = await accounts.hit(f"ocr-ip:{ip}", settings.ocr_ip_rate_limit_per_minute, WINDOW_SECONDS)
    if wait is not None:
        raise _too_many(
            "ip_rate_limited",
            "Too many documents were sent from this network in the last minute. Please wait a moment and try again.",
            wait,
            {"limit": settings.ocr_ip_rate_limit_per_minute, "window_seconds": int(WINDOW_SECONDS)},
        )
    wait = await accounts.hit(f"ocr-user:{user['id']}", settings.ocr_user_rate_limit_per_minute, WINDOW_SECONDS)
    if wait is not None:
        raise _too_many(
            "user_rate_limited",
            "You have sent a lot of documents in the last minute. Please wait a moment and try again.",
            wait,
            {"limit": settings.ocr_user_rate_limit_per_minute, "window_seconds": int(WINDOW_SECONDS)},
        )


async def admit_login(request: Request, username: str, accounts: AccountStore, settings: Settings) -> None:
    """Sign-in attempts per client IP and per username (every attempt counts, right or wrong)."""
    limit = settings.login_rate_limit_per_minute
    for key in (f"login-ip:{client_ip(request, settings)}", f"login-user:{username.lower()[:64]}"):
        wait = await accounts.hit(key, limit, WINDOW_SECONDS)
        if wait is not None:
            raise _too_many("login_rate_limited", "Too many sign-in attempts. Please wait a minute and try again.", wait)


async def admit_assistant(user: dict, accounts: AccountStore, settings: Settings) -> None:
    wait = await accounts.hit(f"assistant-user:{user['id']}", settings.assistant_rate_limit_per_minute, WINDOW_SECONDS)
    if wait is not None:
        raise _too_many(
            "assistant_rate_limited",
            "You have asked the assistant a lot of questions in the last minute. Please wait a moment.",
            wait,
            {"limit": settings.assistant_rate_limit_per_minute, "window_seconds": int(WINDOW_SECONDS)},
        )


async def admit_export_download(user: dict, accounts: AccountStore, settings: Settings) -> None:
    """Single-document downloads per user (each one is generated on the server)."""
    limit = settings.export_rate_limit_per_minute
    wait = await accounts.hit(f"export-user:{user['id']}", limit, WINDOW_SECONDS)
    if wait is not None:
        raise _too_many(
            "rate_limited",
            "You have downloaded a lot of files in the last minute. Please wait a moment and try again.",
            wait,
            {"limit": limit, "window_seconds": int(WINDOW_SECONDS)},
        )


def export_limit(active: int, settings: Settings) -> PlatformError:
    """Too many ZIP exports waiting or being built for this user."""
    return _too_many(
        "export_limit",
        f"You already have {active} exports being prepared. Please wait until one has finished.",
        10,
        {"limit": settings.export_max_active_per_user, "active": active},
    )


def limits_from(settings: Settings) -> Limits:
    return Limits(
        daily_pages=settings.ocr_daily_page_quota,
        max_active_jobs=settings.ocr_max_active_jobs_per_user,
        max_active_global=settings.ocr_max_active_jobs_global,
        max_queued_jobs=settings.max_queued_jobs_per_user,
        max_files_per_batch=settings.max_files_per_batch,
        max_batch_bytes=settings.max_batch_bytes,
        max_batch_pages=settings.max_batch_pages,
        max_job_attempts=settings.max_job_attempts,
    )


class UploadGate:
    """At most MAX_CONCURRENT_UPLOADS uploads per signed-in browser session at the same time, and no
    upload whose declared size is already over the file limit. An ASGI middleware for
    ``POST /api/ocr/process`` that answers *before* the request body is read, so refused uploads
    cost no disk or bandwidth on the server.

    Keyed by the session cookie (a user has one session: signing in replaces it), so no database
    lookup is needed; a request without a cookie passes and is refused by the route (401). The
    counts live in this process (the platform runs as one process) and need not survive a restart.
    """

    PATH = "/api/ocr/process"
    # multipart framing around the file: boundaries, headers, the other form fields
    FORM_OVERHEAD = 1024 * 1024

    def __init__(self, app, settings: Settings) -> None:  # noqa: ANN001 (an ASGI app)
        self.app = app
        self.settings = settings
        self._active: dict[str, int] = {}

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != self.PATH:
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > self.settings.max_upload_bytes + self.FORM_OVERHEAD:
            await _send_error(send, too_large(self.settings.max_upload_bytes))
            return
        key = _session_key(headers.get("cookie", ""))
        if key is None:
            await self.app(scope, receive, send)
            return
        limit = self.settings.max_concurrent_uploads
        if self._active.get(key, 0) >= limit:
            await _send_error(send, _too_many(
                "too_many_uploads",
                f"You are already sending {limit} files at the same time. Please wait for one to finish.",
                2,
                {"limit": limit},
            ))
            return
        self._active[key] = self._active.get(key, 0) + 1
        try:
            await self.app(scope, receive, send)
        finally:
            self._active[key] -= 1
            if not self._active[key]:
                del self._active[key]


def _session_key(cookie_header: str) -> str | None:
    from http.cookies import SimpleCookie

    from .identity import SESSION_COOKIE

    try:
        jar = SimpleCookie(cookie_header)
    except Exception:
        return None
    morsel = jar.get(SESSION_COOKIE)
    return hash_token(morsel.value) if morsel and morsel.value else None


async def _send_error(send, error: PlatformError) -> None:  # noqa: ANN001
    body = {"code": error.code, "message": error.message}
    if error.details:
        body["details"] = error.details
    payload = json.dumps({"error": body}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode()),
               (b"cache-control", b"no-store"), (b"connection", b"close")]
    headers += [(k.lower().encode(), v.encode()) for k, v in (error.headers or {}).items()]
    await send({"type": "http.response.start", "status": error.status_code, "headers": headers})
    await send({"type": "http.response.body", "body": payload})


def refusal(reservation: Reservation, pages: int, accounts: AccountStore, settings: Settings) -> PlatformError:
    """The error for a reservation (or a retry) that did not go through."""
    now = accounts.now()
    status = reservation.status
    if status == "quota":
        resets = next_utc_midnight(now)
        remaining = max(0, settings.ocr_daily_page_quota - reservation.pages_used)
        return _too_many(
            "daily_page_quota_exceeded",
            f"This document has {pages} page(s), but only {remaining} of today's {settings.ocr_daily_page_quota} "
            f"pages are left. The allowance resets at {utc_iso(resets)} (UTC).",
            (resets - now).total_seconds(),
            {
                "limit": settings.ocr_daily_page_quota,
                "used": reservation.pages_used,
                "requested": pages,
                "remaining": remaining,
                "resets_at": utc_iso(resets),
            },
        )
    if status == "queue_full":
        return _too_many(
            "queue_full",
            f"You already have {reservation.open_jobs} documents waiting or being processed (the limit is "
            f"{settings.max_queued_jobs_per_user}). Please wait until some have finished.",
            30,
            {"limit": settings.max_queued_jobs_per_user, "open": reservation.open_jobs},
        )
    if status in ("batch_files", "batch_size", "batch_pages"):
        totals = reservation.batch or {}
        limit, unit, current = {
            "batch_files": (settings.max_files_per_batch, "documents", totals.get("documents", 0)),
            "batch_size": (settings.max_batch_size_mb, "MB", round(totals.get("size_bytes", 0) / 1024 / 1024, 1)),
            "batch_pages": (settings.max_batch_pages, "pages", totals.get("pages", 0)),
        }[status]
        return PlatformError(
            422,
            "batch_limit_exceeded",
            f"This batch cannot take this document: a batch may have at most {limit} {unit} "
            f"(it already has {current}). Start a new batch for the rest.",
            details={"limit": limit, "unit": unit, "current": current, "kind": status},
        )
    if status == "missing":
        return PlatformError(404, "job_not_found", "This document no longer exists.")
    if status == "attempts":
        return PlatformError(
            409,
            "retry_limit_reached",
            f"This document has already been tried {settings.max_job_attempts} times. Please upload it again.",
            details={"limit": settings.max_job_attempts},
        )
    if status == "still_running":
        return _too_many(
            "retry_too_soon",
            "The OCR service may still be working on the previous try. Please retry in a minute.",
            60,
        )
    return PlatformError(409, "not_retryable", "Only a document that failed can be tried again.")
