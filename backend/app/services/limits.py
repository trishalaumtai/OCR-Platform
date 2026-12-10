"""Rate limits, the daily page quota and active-job caps, in one place (docs/ACCESS_CONTROL.md).

Every route that can start OCR work goes through ``admit_ocr_submission`` (rate limits) and
``AccountStore.reserve`` (quota and slots, see routes/ocr.py) before anything is sent to the OCR
client; ``refusal`` turns a refused reservation into the 429 the user sees. All state lives in
SQLite (storage/accounts.py), so limits survive restarts and are shared by every request.
"""

from __future__ import annotations

import math

from fastapi import Request

from ..config import Settings
from ..errors import PlatformError
from ..storage.accounts import AccountStore, Limits, Reservation, next_utc_midnight, utc_iso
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


def limits_from(settings: Settings) -> Limits:
    return Limits(
        daily_pages=settings.ocr_daily_page_quota,
        max_active_jobs=settings.ocr_max_active_jobs_per_user,
        max_active_global=settings.ocr_max_active_jobs_global,
    )


def refusal(reservation: Reservation, pages: int, accounts: AccountStore, settings: Settings) -> PlatformError:
    """The error for a reservation that did not go through."""
    now = accounts.now()
    if reservation.status == "quota":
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
    if reservation.status == "active":
        return _too_many(
            "active_job_limit_exceeded",
            f"You already have {reservation.active_jobs} document(s) being processed (the limit is "
            f"{settings.ocr_max_active_jobs_per_user}). Please wait until one finishes.",
            15,
            {"limit": settings.ocr_max_active_jobs_per_user, "active": reservation.active_jobs},
        )
    return _too_many(
        "service_busy",
        "The OCR service is busy with other documents right now. Please try again in a minute.",
        30,
        {"limit": settings.ocr_max_active_jobs_global},
    )
