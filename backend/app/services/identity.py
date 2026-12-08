"""Who is asking.

There is no sign-in yet (technical-advice item 1), so this is a stand-in: the caller
identifies itself with an ``X-User-Id`` header and defaults to the single local user,
which is exactly how the browser frontend behaves. Every job and file row records its
owner and ownership is enforced (delete is owner-only, lookups are per user), so when
sign-in arrives only this module changes: the identity provider's verified subject
replaces the header, and the ``users.external_sub`` column already matches it.
"""

from __future__ import annotations

import re

from fastapi import Request
from ..errors import PlatformError

USER_ID_HEADER = "X-User-Id"
DEFAULT_USER_SUB = "local"

# Conservative allow-list: letters, digits, and a few separators; 1-128 characters.
_USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@:-]{0,127}$")


def resolve_user_sub(request: Request) -> str:
    """The user id this request acts as (the ``X-User-Id`` header, or the local default)."""
    sub = (request.headers.get(USER_ID_HEADER) or "").strip() or DEFAULT_USER_SUB
    if not _USER_ID_PATTERN.fullmatch(sub):
        raise PlatformError(
            422,
            "invalid_request",
            f"The {USER_ID_HEADER} header must be 1-128 letters, digits, dots, dashes, "
            "underscores, colons or @ characters.",
        )
    return sub
