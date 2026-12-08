"""The persistence layer: SQLAlchemy models, the engine factory and the repository.

Everything the rest of the app needs is exported here; route handlers and services
never import SQLAlchemy themselves or write SQL, so the engine stays swappable
(SQLite today, PostgreSQL later = a DATABASE_URL change plus one job-claim query).
"""

from .database import Database, run_migrations
from .repository import FileDraft, NewJob, PurgeCandidate, StoredJob, StoredUser, UserRepository

__all__ = [
    "Database",
    "FileDraft",
    "NewJob",
    "PurgeCandidate",
    "StoredJob",
    "StoredUser",
    "UserRepository",
    "run_migrations",
]
