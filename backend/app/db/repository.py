"""The repository: the only module that reads or writes the database.

Its interface is deliberately narrow and returns plain dataclasses, so nothing above
this layer imports SQLAlchemy or builds SQL. Dialect-specific statements belong here
(today SQLite needs none beyond the engine setup); when PostgreSQL arrives, only the
job-claim style queries would change, e.g. SELECT ... FOR UPDATE SKIP LOCKED.

Retention is enforced in two ways: every live query filters on expires_at (lazy), and
the sweeper hard-deletes expired and past-grace jobs (see app/services/retention.py).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Sequence

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from .models import FileRow, JobRow, ResultRow, UserRow

# Processing jobs never expire lazily (their result is still expected); a stale one is
# marked failed by the sweeper or at startup, then expires normally.


def utcnow() -> datetime:
    """Naive UTC, matching how the DateTime columns are stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass(frozen=True)
class StoredUser:
    id: uuid.UUID
    external_sub: str
    display_name: str | None


@dataclass(frozen=True)
class FileDraft:
    """A stored file's metadata, inserted together with its job."""

    id: uuid.UUID
    kind: str
    sha256: str
    size_bytes: int
    storage_path: str


@dataclass(frozen=True)
class NewJob:
    """A job about to start: inserted before the OCR call, so an accepted job survives a crash."""

    id: str
    user_id: uuid.UUID
    source: str
    simulated: bool
    goal: str
    options_json: str
    expert_overrides_used: bool
    mock_scenario: str | None
    original_filename: str
    content_type: str | None
    detected_format: str
    size_bytes: int
    service_job_id: str | None = None
    file: FileDraft | None = None
    expires_at: datetime | None = None  # defaults to now + the repository's retention window
    created_at: datetime | None = None


@dataclass(frozen=True)
class StoredJob:
    """Everything the app needs to know about a job; result_json is the raw OCR contract JSON."""

    id: str
    user_id: uuid.UUID
    service_job_id: str | None
    status: str
    source: str
    simulated: bool
    goal: str
    options_json: str
    expert_overrides_used: bool
    mock_scenario: str | None
    original_filename: str
    content_type: str | None
    detected_format: str
    size_bytes: int
    error_code: str | None
    error_detail: str | None
    created_at: datetime
    completed_at: datetime | None
    expires_at: datetime
    deleted_at: datetime | None
    result_json: str | None


@dataclass(frozen=True)
class PurgeCandidate:
    """A job the sweeper is about to hard-delete, with the files to unlink."""

    job_id: str
    file_paths: list[str] = field(default_factory=list)


class UserRepository:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        retention_seconds: float,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = session_factory
        self._retention_seconds = retention_seconds
        self._clock = clock

    # ── users ─────────────────────────────────────────────────────────────────

    async def ensure_user(self, external_sub: str, display_name: str | None = None) -> StoredUser:
        async with self._sessions() as session:
            async with session.begin():
                row = await self._user(session, external_sub)
                if row is None:
                    try:
                        session.add(
                            UserRow(
                                id=uuid.uuid4(),
                                external_sub=external_sub,
                                display_name=display_name,
                                created_at=self._clock(),
                            )
                        )
                        await session.flush()
                    except IntegrityError:  # a concurrent request created the same user
                        await session.rollback()
                    row = await self._user(session, external_sub)
                    if row is None:
                        raise
                return StoredUser(
                    id=row.id, external_sub=row.external_sub, display_name=row.display_name
                )

    @staticmethod
    async def _user(session: AsyncSession, external_sub: str) -> UserRow | None:
        return await session.scalar(select(UserRow).where(UserRow.external_sub == external_sub))

    # ── jobs ──────────────────────────────────────────────────────────────────

    async def create_job(self, job: NewJob) -> None:
        now = job.created_at or self._clock()
        async with self._sessions() as session:
            async with session.begin():
                session.add(
                    JobRow(
                        id=job.id,
                        user_id=job.user_id,
                        status="processing",
                        service_job_id=job.service_job_id,
                        source=job.source,
                        simulated=job.simulated,
                        goal=job.goal,
                        options_json=job.options_json,
                        expert_overrides_used=job.expert_overrides_used,
                        mock_scenario=job.mock_scenario,
                        original_filename=job.original_filename,
                        content_type=job.content_type,
                        detected_format=job.detected_format,
                        size_bytes=job.size_bytes,
                        created_at=now,
                        expires_at=job.expires_at or self._expiry(now),
                    )
                )
                if job.file is not None:
                    await session.execute(
                        insert(FileRow).values(
                            id=job.file.id,
                            job_id=job.id,
                            kind=job.file.kind,
                            sha256=job.file.sha256,
                            size_bytes=job.file.size_bytes,
                            storage_path=job.file.storage_path,
                            created_at=now,
                        )
                    )

    async def set_service_job(self, job_id: str, service_job_id: str) -> None:
        """Remember which OCR-service job belongs to this platform job (async flows)."""
        async with self._sessions() as session:
            async with session.begin():
                await session.execute(
                    update(JobRow)
                    .where(JobRow.id == job_id)
                    .values(service_job_id=service_job_id)
                )

    async def get_job(
        self, job_id: str, *, owner_id: uuid.UUID | None = None
    ) -> StoredJob | None:
        """Live jobs only: hidden once deleted, and lazily filtered on expires_at."""
        return await self._find(JobRow.id == job_id, owner_id=owner_id)

    async def find_by_service_job(
        self, service_job_id: str, *, owner_id: uuid.UUID | None = None
    ) -> StoredJob | None:
        """Used by the picture proxy: results carry the OCR service's own job id."""
        return await self._find(JobRow.service_job_id == service_job_id, owner_id=owner_id)

    async def processing_jobs(self) -> list[StoredJob]:
        """Jobs still waiting on the OCR service (startup reconciliation polls these)."""
        query = (
            select(JobRow, ResultRow.result_json)
            .outerjoin(ResultRow, ResultRow.job_id == JobRow.id)
            .where(JobRow.status == "processing", JobRow.deleted_at.is_(None))
            .order_by(JobRow.created_at)
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return [self._stored(row, result_json) for row, result_json in rows]

    async def files_for_job(self, job_id: str) -> list[FileDraft]:
        """The file metadata recorded for a job (tests and the sweeper use this)."""
        async with self._sessions() as session:
            rows = (
                await session.execute(select(FileRow).where(FileRow.job_id == job_id))
            ).scalars().all()
        return [
            FileDraft(
                id=row.id,
                kind=row.kind,
                sha256=row.sha256,
                size_bytes=row.size_bytes,
                storage_path=row.storage_path,
            )
            for row in rows
        ]

    def now(self) -> datetime:
        return self._clock()

    async def _find(
        self, condition: ColumnElement[bool], *, owner_id: uuid.UUID | None
    ) -> StoredJob | None:
        query = (
            select(JobRow, ResultRow.result_json)
            .outerjoin(ResultRow, ResultRow.job_id == JobRow.id)
            .where(
                condition,
                JobRow.deleted_at.is_(None),
                self._live_filter(),
            )
        )
        if owner_id is not None:
            query = query.where(JobRow.user_id == owner_id)
        async with self._sessions() as session:
            row = (await session.execute(query)).first()
        return self._stored(*row) if row else None

    def _live_filter(self) -> ColumnElement[bool]:
        """Lazy retention: expired rows are invisible, except jobs still being processed."""
        now = self._clock()
        return (JobRow.expires_at > now) | (JobRow.status == "processing")

    @staticmethod
    def _stored(row: JobRow, result_json: str | None) -> StoredJob:
        return StoredJob(
            id=row.id,
            user_id=row.user_id,
            service_job_id=row.service_job_id,
            status=row.status,
            source=row.source,
            simulated=row.simulated,
            goal=row.goal,
            options_json=row.options_json,
            expert_overrides_used=row.expert_overrides_used,
            mock_scenario=row.mock_scenario,
            original_filename=row.original_filename,
            content_type=row.content_type,
            detected_format=row.detected_format,
            size_bytes=row.size_bytes,
            error_code=row.error_code,
            error_detail=row.error_detail,
            created_at=row.created_at,
            completed_at=row.completed_at,
            expires_at=row.expires_at,
            deleted_at=row.deleted_at,
            result_json=result_json,
        )

    # ── results ───────────────────────────────────────────────────────────────

    async def complete_job(
        self, job_id: str, *, result_json: str, completed_at: datetime | None = None
    ) -> None:
        """Store the result and start the retention clock."""
        now = completed_at or self._clock()
        async with self._sessions() as session:
            async with session.begin():
                await session.execute(
                    update(JobRow)
                    .where(JobRow.id == job_id)
                    .values(status="done", completed_at=now, expires_at=self._expiry(now))
                )
                await session.execute(
                    insert(ResultRow)
                    .values(job_id=job_id, result_json=result_json, created_at=now)
                )

    async def fail_job(
        self, job_id: str, error_code: str, *, error_detail: str | None = None
    ) -> None:
        async with self._sessions() as session:
            async with session.begin():
                await session.execute(
                    update(JobRow)
                    .where(JobRow.id == job_id)
                    .values(status="failed", error_code=error_code, error_detail=error_detail)
                )

    # ── deletion ──────────────────────────────────────────────────────────────

    async def soft_delete_job(self, job_id: str, owner_id: uuid.UUID) -> bool:
        """Owner-only: set deleted_at; the sweeper purges the row after the grace window."""
        async with self._sessions() as session:
            async with session.begin():
                result = await session.execute(
                    update(JobRow)
                    .where(
                        JobRow.id == job_id,
                        JobRow.user_id == owner_id,
                        JobRow.deleted_at.is_(None),
                    )
                    .values(deleted_at=self._clock())
                )
                return bool(result.rowcount)

    # ── sweeper support ───────────────────────────────────────────────────────

    async def fail_stale_processing(self, *, older_than: datetime) -> list[str]:
        """Jobs still 'processing' past the OCR service's TTL can never finish."""
        async with self._sessions() as session:
            async with session.begin():
                ids = (
                    (
                        await session.execute(
                            select(JobRow.id).where(
                                JobRow.status == "processing",
                                JobRow.deleted_at.is_(None),
                                JobRow.created_at < older_than,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if ids:
                    await session.execute(
                        update(JobRow)
                        .where(JobRow.id.in_(ids))
                        .values(status="failed", error_code="job_expired_at_service")
                    )
                return list(ids)

    async def find_purgeable(
        self, *, now: datetime, grace_seconds: float
    ) -> list[PurgeCandidate]:
        """Expired jobs, plus soft-deleted ones whose grace window has passed."""
        query = (
            select(JobRow.id, FileRow.storage_path)
            .outerjoin(FileRow, FileRow.job_id == JobRow.id)
            .where(
                # hard-expired (not within a still-open grace window), or soft-deleted
                # long enough ago that the grace window has closed
                (JobRow.expires_at < now)
                & (JobRow.deleted_at.is_(None) | (JobRow.deleted_at < now - timedelta(seconds=grace_seconds)))
                | (JobRow.deleted_at.is_not(None) & (JobRow.deleted_at < now - timedelta(seconds=grace_seconds)))
            )
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        candidates: dict[str, list[str]] = {}
        for job_id, path in rows:
            candidates.setdefault(job_id, [])
            if path is not None:
                candidates[job_id].append(path)
        return [PurgeCandidate(job_id, paths) for job_id, paths in candidates.items()]

    async def delete_jobs(self, job_ids: Sequence[str]) -> int:
        """Hard delete; results and file rows go with them (ON DELETE CASCADE)."""
        if not job_ids:
            return 0
        async with self._sessions() as session:
            async with session.begin():
                result = await session.execute(delete(JobRow).where(JobRow.id.in_(list(job_ids))))
                return int(result.rowcount or 0)

    def _expiry(self, now: datetime) -> datetime:
        return now + timedelta(seconds=self._retention_seconds)
