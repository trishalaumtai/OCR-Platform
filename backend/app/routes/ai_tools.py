"""AI document tools for one finished document (contract §3.3). They run in the background.

    POST   /api/ocr/jobs/{job_id}/ai                                    start a tool (202 AiTask)
    GET    /api/ocr/jobs/{job_id}/ai                                    this document's tasks, newest first
    GET    /api/ocr/jobs/{job_id}/ai/{task_id}                          one task (poll it while queued/running)
    DELETE /api/ocr/jobs/{job_id}/ai/{task_id}
    POST   /api/ocr/jobs/{job_id}/ai/{task_id}/suggestions/{id}        accept or reject a suggestion

Document text goes to the model only after an explicit ``consent: true`` in the request (checked
here, before anything else), only for the signed-in owner's document, and only through the
configured model server. Results are stored with the task, never in the job: the OCR result and
the user's corrections are not changed. Logs carry ids, the tool and codes, never text.

The ``compare`` tool (params ``{"other": job_id}``) explains the differences between this document
and another finished document of the same user; consent covers both documents' text. Its task
expires with the earlier of the two documents and is deleted when either is deleted.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, Path, Request
from pydantic import ValidationError

from ..config import Settings
from ..dependencies import get_accounts, get_ai_tasks, get_settings, get_store, get_user
from ..errors import PlatformError
from ..schemas.ai_tools import PARAMS, AiTask, AiTaskRequest, DeletedAiTask, SuggestionStatusRequest
from .compare import finished_job, same_document
from ..services.ai_tools.text import document_pages
from ..services.ai_tools.tools import DocumentTooLong, check_length, source_language, text_length
from ..services.document_processing import JOB_GONE
from ..services.identity import owner_of
from ..services.limits import admit_assistant
from ..storage.accounts import AccountStore
from ..storage.ai_tasks import AiTaskStore
from ..storage.documents import DocumentStore

router = APIRouter(prefix="/ocr/jobs/{job_id}/ai", tags=["ai-tools"])
log = logging.getLogger(__name__)

ID = r"^[A-Za-z0-9_-]{1,100}$"
SUGGESTION_ID = r"^s\d{1,5}$"
TASK_GONE = "This AI result no longer exists (it was deleted, or it expired with its document)."
LANGUAGE_NAMES = {"en": "English", "ms": "Bahasa Melayu"}
AI_LIMIT_RETRY_SECONDS = 10


def _task(body: dict) -> AiTask:
    return AiTask.model_validate({k: v for k, v in body.items() if k not in ("owner", "user_id")})


async def _own_job(job_id: str, store: DocumentStore, owner: str) -> dict:
    job = await store.get_job(job_id, owner=owner)
    if job is None:
        raise PlatformError(404, "job_not_found", JOB_GONE)
    return job


@router.post(
    "",
    status_code=202,
    response_model=AiTask,
    responses={
        404: {"description": "job_not_found (unknown, expired, deleted or not this user's; compare: either document)"},
        409: {"description": "job_not_done (compare: either document), or fields_not_extracted (fields tool)"},
        422: {"description": "consent_required, invalid_request (params, same source and target, no text), "
                             "document_too_long, or same_document (compare with itself)"},
        429: {"description": "assistant_rate_limited, or ai_limit (AI_MAX_ACTIVE_PER_USER), with Retry-After"},
        503: {"description": "assistant_disabled"},
    },
    summary="Run an AI document tool",
)
async def start_task(
    body: AiTaskRequest,
    request: Request,
    job_id: str = Path(pattern=ID),
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    ai_tasks: AiTaskStore = Depends(get_ai_tasks),
    accounts: AccountStore = Depends(get_accounts),
    user: dict = Depends(get_user),
) -> AiTask:
    """Queue a tool over this document's reviewed text (the user's corrections included). Follow it
    with ``GET .../ai/{task_id}``; ``progress`` counts model requests done and planned."""
    if body.consent is not True:
        raise PlatformError(
            422, "consent_required", "Please confirm that this document's text may be sent to the AI model."
        )
    if request.app.state.llm_client is None:
        raise PlatformError(503, "assistant_disabled", "The AI assistant is turned off on this platform.")
    try:
        params = PARAMS[body.tool].model_validate(body.params).model_dump()
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e.get('loc', ()))}: {e.get('msg')}".lstrip(": ") for e in error.errors()
        )
        raise PlatformError(422, "invalid_request", f"params: {problems}") from None
    if body.tool == "translation" and params["source"] == params["target"]:
        raise PlatformError(422, "invalid_request", "The source and target languages are the same.")
    if body.tool == "compare" and params["other"] == job_id:
        raise same_document()
    await admit_assistant(user, accounts, settings)

    owner = owner_of(user)
    job = await _own_job(job_id, store, owner)
    if job.get("status") != "done" or not job.get("result"):
        raise PlatformError(409, "job_not_done", "This document has not finished processing yet.")
    if body.tool == "fields" and not job.get("fields"):
        raise PlatformError(409, "fields_not_extracted", "Key information has not been extracted for this document.")
    other = await finished_job(store, params["other"], owner) if body.tool == "compare" else None
    pages = await asyncio.to_thread(document_pages, job)
    if not pages and other is not None:
        pages = await asyncio.to_thread(document_pages, other)  # compare: some text in either document
    if not pages:
        raise PlatformError(422, "invalid_request", "This document has no recognised text to work with.")
    try:
        check_length(body.tool, params, job, pages, settings)
    except DocumentTooLong:
        raise PlatformError(
            422,
            "document_too_long",
            "This document is too long for this AI tool.",
            details={"limit": settings.ai_max_document_chars, "chars": text_length(body.tool, params, job, pages)},
        ) from None
    if body.tool == "translation" and params["source"] == "auto":
        detected = source_language(params, pages)
        if detected == params["target"]:
            raise PlatformError(
                422,
                "invalid_request",
                f"This document already appears to be in {LANGUAGE_NAMES[detected]}.",
                details={"detected": detected},
            )

    task = ai_tasks.new_task(
        uuid.uuid4().hex,
        job_id=job_id,
        owner=owner,
        user_id=user["id"],
        tool=body.tool,
        language=body.language,
        params=params,
        # Never kept longer than its document (compare: than the earlier of its two documents).
        expires_at=min(job["expires_at"], other["expires_at"]) if other is not None else job["expires_at"],
    )
    active = await ai_tasks.create(task, max_active=settings.ai_max_active_per_user)
    if active is not None:
        raise PlatformError(
            429,
            "ai_limit",
            f"You already have {active} AI tasks running. Please wait until one has finished.",
            details={"limit": settings.ai_max_active_per_user, "active": active,
                     "retry_after_seconds": AI_LIMIT_RETRY_SECONDS},
            headers={"Retry-After": str(AI_LIMIT_RETRY_SECONDS)},
        )
    request.app.state.ai_worker.notify()
    log.info("ai task queued", extra={"task_id": task["id"], "job_id": job_id, "tool": body.tool})
    return _task(task)


@router.get("", response_model=list[AiTask], summary="AI results of this document")
async def list_tasks(
    job_id: str = Path(pattern=ID),
    store: DocumentStore = Depends(get_store),
    ai_tasks: AiTaskStore = Depends(get_ai_tasks),
    user: dict = Depends(get_user),
) -> list[AiTask]:
    owner = owner_of(user)
    await _own_job(job_id, store, owner)
    return [_task(task) for task in await ai_tasks.list_for_job(job_id, owner=owner)]


async def _own_task(job_id: str, task_id: str, ai_tasks: AiTaskStore, owner: str) -> dict:
    task = await ai_tasks.get(task_id, owner=owner, job_id=job_id)
    if task is None:
        raise PlatformError(404, "ai_task_not_found", TASK_GONE)
    return task


@router.get(
    "/{task_id}",
    response_model=AiTask,
    responses={404: {"description": "ai_task_not_found"}},
    summary="One AI task and its result",
)
async def get_task(
    job_id: str = Path(pattern=ID),
    task_id: str = Path(pattern=ID),
    ai_tasks: AiTaskStore = Depends(get_ai_tasks),
    user: dict = Depends(get_user),
) -> AiTask:
    return _task(await _own_task(job_id, task_id, ai_tasks, owner_of(user)))


@router.delete(
    "/{task_id}",
    response_model=DeletedAiTask,
    responses={404: {"description": "ai_task_not_found"}},
    summary="Delete an AI result (a running task stops)",
)
async def delete_task(
    job_id: str = Path(pattern=ID),
    task_id: str = Path(pattern=ID),
    ai_tasks: AiTaskStore = Depends(get_ai_tasks),
    user: dict = Depends(get_user),
) -> DeletedAiTask:
    if not await ai_tasks.delete(task_id, owner=owner_of(user), job_id=job_id):
        raise PlatformError(404, "ai_task_not_found", TASK_GONE)
    return DeletedAiTask(task_id=task_id)


@router.post(
    "/{task_id}/suggestions/{suggestion_id}",
    response_model=AiTask,
    responses={
        404: {"description": "ai_task_not_found (unknown task, or no suggestion with this id)"},
        422: {"description": "invalid_request: this task has no suggestions (not a finished review or fields task)"},
    },
    summary="Accept or reject one suggestion",
)
async def set_suggestion(
    body: SuggestionStatusRequest,
    job_id: str = Path(pattern=ID),
    task_id: str = Path(pattern=ID),
    suggestion_id: str = Path(pattern=SUGGESTION_ID),
    ai_tasks: AiTaskStore = Depends(get_ai_tasks),
    user: dict = Depends(get_user),
) -> AiTask:
    """Only records the decision. Applying an accepted suggestion is a separate, undoable edit the
    browser makes (a text correction, or a field correction)."""
    owner = owner_of(user)
    task = await _own_task(job_id, task_id, ai_tasks, owner)
    if task["tool"] not in ("review", "fields") or task["status"] != "done":
        raise PlatformError(422, "invalid_request", "This AI result has no suggestions.")
    updated = await ai_tasks.set_suggestion_status(
        task_id, owner=owner, job_id=job_id, suggestion_id=suggestion_id, status=body.status
    )
    if updated is None:
        raise PlatformError(404, "ai_task_not_found", TASK_GONE)
    if updated is False:
        raise PlatformError(404, "ai_task_not_found", "This suggestion does not exist.")
    return _task(updated)
