"""AI assistant endpoints. The browser talks only to these; it never reaches the model server.

Both need a signed-in user. Chat has its own per-user rate limit (ASSISTANT_RATE_LIMIT_PER_MINUTE);
it does not use the OCR page quota."""

from __future__ import annotations

import ipaddress
import logging
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request

from ..config import Settings
from ..dependencies import get_accounts, get_settings, get_user
from ..errors import PlatformError
from ..schemas.assistant import AssistantChatRequest, AssistantChatResponse, AssistantStatus
from ..services.llm.base import LlmClient, LlmError
from ..services.limits import admit_assistant
from ..services.llm.prompt import build_prompt
from ..storage.accounts import AccountStore

router = APIRouter(prefix="/assistant", tags=["assistant"])
log = logging.getLogger(__name__)


def get_llm_client(request: Request) -> LlmClient | None:
    return request.app.state.llm_client


def model_location(settings: Settings, llm: LlmClient | None) -> str:
    if llm is None or llm.mock:
        return "mock"
    host = (urlsplit(settings.llm_base_url).hostname or "").lower()
    if host == "localhost":
        return "platform_server"
    try:
        return "platform_server" if ipaddress.ip_address(host).is_loopback else "other_server"
    except ValueError:
        return "other_server"


@router.get("/status", response_model=AssistantStatus, summary="Is the AI assistant available?")
async def assistant_status(
    settings: Settings = Depends(get_settings),
    llm: LlmClient | None = Depends(get_llm_client),
    _user: dict = Depends(get_user),
) -> AssistantStatus:
    """Safe to show in the UI: never includes the model server URL or any key."""
    if llm is None:
        available, reason = False, "assistant_disabled"
    else:
        check = await llm.availability()
        available, reason = check.available, check.reason
    return AssistantStatus(
        enabled=llm is not None,
        available=available,
        mode=settings.llm_mode,
        provider=llm.provider if llm else settings.llm_provider,
        model=llm.model if llm else None,
        mock=bool(llm and llm.mock),
        reason=reason,
        max_message_chars=settings.llm_max_message_chars,
        max_context_chars=settings.llm_max_context_chars,
        model_location=model_location(settings, llm),
    )


@router.post(
    "/chat",
    response_model=AssistantChatResponse,
    summary="Ask the AI assistant",
    responses={
        401: {"description": "Not signed in"},
        422: {"description": "Empty or too long message, unsupported language, too much history"},
        429: {"description": "assistant_rate_limited"},
        502: {"description": "The model server failed or answered with something unreadable"},
        503: {"description": "Assistant disabled, model server unreachable, or model not installed"},
        504: {"description": "The model took longer than LLM_TIMEOUT_SECONDS"},
    },
)
async def assistant_chat(
    body: AssistantChatRequest,
    settings: Settings = Depends(get_settings),
    llm: LlmClient | None = Depends(get_llm_client),
    user: dict = Depends(get_user),
    accounts: AccountStore = Depends(get_accounts),
) -> AssistantChatResponse:
    if llm is None:
        raise PlatformError(503, "assistant_disabled", "The AI assistant is turned off on this platform.")
    if len(body.message) > settings.llm_max_message_chars:
        raise PlatformError(
            422, "message_too_long", f"Please keep your message under {settings.llm_max_message_chars} characters."
        )
    await admit_assistant(user, accounts, settings)

    prompt = build_prompt(body, settings)
    try:
        reply = await llm.chat(prompt.messages)
    except LlmError as exc:
        # No fallback to mock replies: the user sees that the real assistant is unavailable.
        raise PlatformError(exc.status_code, exc.code, exc.message) from None

    log.info(
        "assistant reply",
        extra={"language": body.language, "with_document": prompt.document_context_used, "mode": settings.llm_mode},
    )
    return AssistantChatResponse(
        reply=reply,
        language=body.language,
        mode=settings.llm_mode,
        provider=llm.provider,
        model=llm.model,
        mock=llm.mock,
        document_context_used=prompt.document_context_used,
        document_context_truncated=prompt.document_context_truncated,
    )
