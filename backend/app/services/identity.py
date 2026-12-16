"""Who is asking: a signed-in user (technical advice item 1). See docs/ACCESS_CONTROL.md.

- Accounts are created by an administrator (``python -m scripts.users create <name>``); there is no
  public sign-up, so nobody can create accounts to get more quota.
- Passwords are hashed with Argon2id (``argon2-cffi``). Plain passwords are never stored or logged.
- Signing in issues a random session token in an HttpOnly cookie. The database keeps only its SHA-256,
  with an expiry; signing out deletes it, and disabling a user or changing a password ends all sessions.
- The owner of every stored document is ``user:<user id>``, derived on the server from the session.
  Nothing the browser sends can choose another identity.
- Documents created by the earlier anonymous sessions keep their old owner value, so no account can
  see them; they expire through the normal 24-hour retention.
- Cross-site requests: the cookie is ``SameSite=Lax``, and every state-changing request whose
  ``Origin`` is not one of ``CORS_ORIGINS`` (or the backend itself) is refused (``check_origin``).
"""

from __future__ import annotations

import ipaddress
import re
from datetime import timedelta
from urllib.parse import urlparse

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Request, Response

from ..config import Settings
from ..errors import PlatformError
from ..storage.accounts import AccountStore

SESSION_COOKIE = "ocr_session"
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{40,64}$")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._@-]{3,64}$")

_hasher = PasswordHasher()
# Verified against when the username does not exist, so a wrong name takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash("not-a-real-password")

AUTH_REQUIRED = PlatformError(401, "auth_required", "Please sign in to continue.")
LOGIN_FAILED = PlatformError(401, "login_failed", "The username or password is not correct.")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def owner_of(user: dict) -> str:
    return f"user:{user['id']}"


# ── client address ────────────────────────────────────────────────────────────


def client_ip(request: Request, settings: Settings) -> str:
    """The client's address for rate limiting.

    The direct peer is the client unless it is one of TRUSTED_PROXY_IPS; only then is
    ``X-Forwarded-For`` read, from the right, skipping further trusted proxies. A client talking to
    the backend directly cannot pick its own address by sending that header.
    (Run uvicorn with ``--no-proxy-headers`` so uvicorn does not rewrite the peer address itself.)
    """
    peer = request.client.host if request.client else "unknown"
    networks = settings.trusted_proxy_networks
    if not networks or not _in(peer, networks):
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    for hop in reversed(hops):
        if not _in(hop, networks):
            return hop if _valid_ip(hop) else peer
    return peer


def _valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _in(address: str, networks: list) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


# ── cross-site request check ──────────────────────────────────────────────────


def check_origin(request: Request, settings: Settings) -> None:
    """Refuse state-changing requests sent by another site's page (CSRF). Browsers always send
    ``Origin`` on cross-origin POST/PUT/DELETE; requests without it (curl, scripts) carry no
    browser cookies by accident, so they are allowed."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if settings.allow_any_origin:
        # Preview/review deployment behind a proxy that rewrites Host: the browser's Origin can
        # never be matched here. Explicit opt-in only (ALLOW_ANY_ORIGIN), never in production.
        return
    origin = request.headers.get("origin")
    if origin is None:
        return
    own = f"{request.url.scheme}://{request.url.netloc}"
    # The public scheme may differ from what this process sees (a TLS-terminating proxy in front
    # of nginx forwards plain http), so compare hosts: a request is same-site when the browser's
    # Origin host matches the Host it addressed. Cross-site POSTs still come from another host.
    try:
        origin_host = urlparse(origin).netloc.lower()
    except ValueError:
        origin_host = ""
    same_host = bool(origin_host) and origin_host == request.url.netloc.lower()
    if origin != own and not same_host and origin not in settings.cors_origin_list:
        raise PlatformError(403, "origin_not_allowed", "This request came from a page that is not allowed to use the platform.")


# ── sessions ──────────────────────────────────────────────────────────────────


def session_token(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    return token if _TOKEN_PATTERN.fullmatch(token) else None


async def current_user(request: Request, accounts: AccountStore) -> dict:
    """The signed-in, active user, or 401 ``auth_required`` / 403 ``account_disabled``."""
    token = session_token(request)
    user = await accounts.session_user(token) if token else None
    if user is None:
        raise AUTH_REQUIRED
    if not user["active"]:
        raise PlatformError(403, "account_disabled", "This account has been disabled. Please contact the administrator.")
    return user


async def sign_in(
    request: Request, response: Response, accounts: AccountStore, settings: Settings, username: str, password: str
) -> dict:
    """Check the password and start a new session (any session cookie sent along is ended first,
    so a session id can never be fixed by someone else)."""
    user = await accounts.find_user_async(username) if USERNAME_PATTERN.fullmatch(username) else None
    try:
        _hasher.verify(user["password_hash"] if user else _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        raise LOGIN_FAILED from None
    if user is None:
        raise LOGIN_FAILED
    if not user["active"]:
        raise PlatformError(403, "account_disabled", "This account has been disabled. Please contact the administrator.")
    if _hasher.check_needs_rehash(user["password_hash"]):
        await accounts.update_password_hash(user["id"], _hasher.hash(password))
    old = session_token(request)
    if old:
        await accounts.end_session(old)
    token, expires = await accounts.create_session(user["id"], timedelta(hours=settings.auth_session_hours))
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(settings.auth_session_hours * 3600),
        httponly=True,  # not readable by page scripts
        secure=not settings.is_development,  # HTTPS only outside development
        samesite="lax",
        path="/api",
    )
    return {"id": user["id"], "username": user["username"], "session_expires_at": expires}


async def sign_out(request: Request, response: Response, accounts: AccountStore) -> None:
    token = session_token(request)
    if token:
        await accounts.end_session(token)
    response.delete_cookie(SESSION_COOKIE, path="/api")
