"""Sign-in, sign-out, the current user and their usage. There is no sign-up route: accounts are
created by an administrator with ``python -m scripts.users`` (docs/ACCESS_CONTROL.md)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from ..config import Settings
from ..dependencies import get_accounts, get_settings, get_user
from ..services.identity import sign_in, sign_out
from ..services.limits import admit_login
from ..storage.accounts import AccountStore, utc_iso

router = APIRouter(tags=["account"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class CurrentUser(BaseModel):
    username: str
    session_expires_at: str | None = None


class Usage(BaseModel):
    """Today's usage for the signed-in user. The day is a UTC calendar day."""

    daily_page_limit: int
    pages_used: int
    pages_remaining: int
    resets_at: str
    active_jobs: int
    active_job_limit: int
    queued_jobs: int = 0


@router.post(
    "/auth/login",
    response_model=CurrentUser,
    summary="Sign in",
    responses={401: {"description": "login_failed"}, 403: {"description": "account_disabled"}, 429: {"description": "login_rate_limited"}},
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    accounts: AccountStore = Depends(get_accounts),
) -> CurrentUser:
    """Checks the password and sets the HttpOnly session cookie. The same message is given for an
    unknown user and a wrong password."""
    await admit_login(request, body.username, accounts, settings)
    user = await sign_in(request, response, accounts, settings, body.username.strip(), body.password)
    return CurrentUser(username=user["username"], session_expires_at=utc_iso(user["session_expires_at"]))


@router.post("/auth/logout", status_code=204, summary="Sign out")
async def logout(request: Request, accounts: AccountStore = Depends(get_accounts)) -> Response:
    """Ends the session on the server and clears the cookie. Safe to call when not signed in."""
    response = Response(status_code=204)
    await sign_out(request, response, accounts)
    return response


@router.get("/auth/me", response_model=CurrentUser, summary="The signed-in user")
async def me(user: dict = Depends(get_user)) -> CurrentUser:
    return CurrentUser(username=user["username"])


@router.get("/account/usage", response_model=Usage, summary="Today's pages and active jobs")
async def usage(
    user: dict = Depends(get_user),
    settings: Settings = Depends(get_settings),
    accounts: AccountStore = Depends(get_accounts),
) -> Usage:
    used, active, queued, resets = await accounts.usage(user["id"])
    return Usage(
        daily_page_limit=settings.ocr_daily_page_quota,
        pages_used=used,
        pages_remaining=max(0, settings.ocr_daily_page_quota - used),
        resets_at=utc_iso(resets),
        active_jobs=active,
        active_job_limit=settings.ocr_max_active_jobs_per_user,
        queued_jobs=queued,
    )
