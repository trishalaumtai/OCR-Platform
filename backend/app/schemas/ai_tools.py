"""API shapes for the AI document tools (``/api/ocr/jobs/{job_id}/ai``, contract §3.3).

The browser chooses the tool, the reply language and the tool's parameters, and must send
``consent: true`` (checked in the route, so a missing or non-true value answers 422
``consent_required`` rather than a generic validation error). It can never choose the model, the
prompt or which text is sent: unknown fields are rejected (``extra="forbid"``).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Tool = Literal["summary", "translation", "question", "find", "review", "fields", "compare"]
Language = Literal["en", "ms"]
TaskStatus = Literal["queued", "running", "done", "failed"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AiTaskRequest(_Strict):
    tool: Tool
    # Must be literally true: the user agreed to send this document's text to the model.
    consent: Any = None
    language: Language = "en"
    params: dict[str, Any] = Field(default_factory=dict)


class SummaryParams(_Strict):
    length: Literal["short", "detailed"] = "short"


class TranslationParams(_Strict):
    target: Language
    source: Literal["auto", "en", "ms"] = "auto"


def _trimmed(value: str, limit: int) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be empty")
    if len(value) > limit:
        raise ValueError(f"must be at most {limit} characters")
    return value


class QuestionParams(_Strict):
    question: str = Field(max_length=4000)

    @field_validator("question")
    @classmethod
    def _check(cls, value: str) -> str:
        return _trimmed(value, 1000)


class FindParams(_Strict):
    request: str = Field(max_length=2000)

    @field_validator("request")
    @classmethod
    def _check(cls, value: str) -> str:
        return _trimmed(value, 500)


class ReviewParams(_Strict):
    # Zero-based page indexes to review; null = every page.
    pages: list[int] | None = Field(default=None, max_length=1000)

    @field_validator("pages")
    @classmethod
    def _check(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        if any(page < 0 for page in value):
            raise ValueError("pages are zero-based indexes")
        return sorted(set(value))


class FieldsParams(_Strict):
    pass


class CompareParams(_Strict):
    # The other document (the task's own job is the first one). Must be the user's and finished.
    other: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")


PARAMS: dict[str, type[BaseModel]] = {
    "summary": SummaryParams,
    "translation": TranslationParams,
    "question": QuestionParams,
    "find": FindParams,
    "review": ReviewParams,
    "fields": FieldsParams,
    "compare": CompareParams,
}


class AiProgress(BaseModel):
    done: int
    total: int


class AiTask(BaseModel):
    """A stored task without its owner. ``result`` depends on the tool (contract §3.4)."""

    v: int = 1
    id: str
    job_id: str
    tool: Tool
    status: TaskStatus
    language: Language
    params: dict[str, Any]
    created_at: str
    updated_at: str
    started_at: str | None = None
    finished_at: str | None = None
    expires_at: str
    progress: AiProgress
    result: dict[str, Any] | None = None
    error_code: str | None = None
    model: str | None = None
    pages_used: list[int] = []


class SuggestionStatusRequest(_Strict):
    status: Literal["accepted", "rejected"]


class DeletedAiTask(BaseModel):
    status: Literal["deleted"] = "deleted"
    task_id: str
