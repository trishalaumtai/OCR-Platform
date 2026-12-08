"""SQLAlchemy 2.0 declarative models for the platform's tables.

The types are deliberately engine-agnostic (``sa.Uuid``, ``sa.Text``, ``sa.DateTime``),
so the Alembic migration works on SQLite and PostgreSQL alike. Timestamps are stored
without a timezone and are always UTC.

Jobs are identified by a *platform* job id: for background jobs that is the OCR
service's job id (so the poll URL the frontend already uses keeps working), for
synchronous results it is a UUID generated here. ``service_job_id`` records which
OCR-service job produced the result, for the picture proxy and reconciliation.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy import CheckConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class JobStatus(str, enum.Enum):
    processing = "processing"
    done = "done"
    failed = "failed"


class UserRow(Base):
    """A platform user. Sign-in (technical-advice item 1) will fill ``external_sub`` from the
    identity provider; until then it is the value of the ``X-User-Id`` header (or the default
    local user), so ownership is already enforced end to end."""

    __tablename__ = "users"

    id: Mapped[Uuid] = mapped_column(Uuid(), primary_key=True)
    external_sub: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class JobRow(Base):
    """One document processing run, with per-user ownership and retention fields."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('processing', 'done', 'failed')",
            name="ck_jobs_status",
        ),
        Index("ix_jobs_user_created", "user_id", "created_at"),
        Index("ix_jobs_expiry", "status", "expires_at"),
        Index("ix_jobs_service_job_id", "service_job_id"),
    )

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[Uuid] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Which OCR-service job produced (or will produce) the result. The picture proxy looks
    # results up by it, and startup reconciliation re-polls it.
    service_job_id: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # Everything needed to rebuild the final response when the job finishes.
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    goal: Mapped[str] = mapped_column(String(32), nullable=False)
    options_json: Mapped[str] = mapped_column(Text, nullable=False)
    expert_overrides_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mock_scenario: Mapped[str | None] = mapped_column(String(32), nullable=True)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_format: Mapped[str] = mapped_column(String(16), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ResultRow(Base):
    """The OCR result of a finished job. The text lives in the database, never in logs."""

    __tablename__ = "results"

    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    # The full OCR result in the service's contract shape (JSON), passed through unchanged.
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class FileRow(Base):
    """Metadata of a file stored on disk under DATA_DIR. The bytes never go in the database."""

    __tablename__ = "files"
    __table_args__ = (Index("ix_files_job", "job_id"),)

    id: Mapped[Uuid] = mapped_column(Uuid(), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # upload | export | page_image
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # DATA_DIR-relative, UUID-named: DATA_DIR/files/<aa>/<uuid>. Never the document's filename.
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
