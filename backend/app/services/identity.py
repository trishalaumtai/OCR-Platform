"""Who is asking: an anonymous browser session, until sign-in exists (technical-advice item 1).

The first request from a browser gets a random session token in an HttpOnly cookie, set by the
server. The browser cannot read it from JavaScript, and nothing the browser sends can choose
another user's identity: a job's owner is a hash of the token, so only the browser holding that
token sees, downloads, corrects or deletes the job. Another browser (or a cleared cookie) is a new,
separate user with no documents.

When real sign-in arrives, only ``resolve_owner`` changes: the identity provider's verified user id
replaces the cookie hash, and ownership checks everywhere else stay the same.
"""

from __future__ import annotations

import hashlib
import re
import secrets

from fastapi import Request, Response

from ..config import Settings

SESSION_COOKIE = "ocr_session"
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{40,64}$")


def owner_for_token(token: str) -> str:
    """The stored owner id: a hash, so the database never holds a usable session token."""
    return hashlib.sha256(token.encode("ascii")).hexdigest()[:32]


def resolve_owner(request: Request, response: Response, settings: Settings) -> str:
    """The owner id for this request, issuing a new session cookie if there is no valid one."""
    token = request.cookies.get(SESSION_COOKIE, "")
    if not _TOKEN_PATTERN.fullmatch(token):
        token = secrets.token_urlsafe(32)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=settings.session_days * 86400,
            httponly=True,  # not readable by page scripts
            secure=not settings.is_development,  # HTTPS only outside development
            samesite="lax",
            path="/api",
        )
    return owner_for_token(token)
