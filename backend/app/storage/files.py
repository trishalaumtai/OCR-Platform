"""Where uploaded documents live on disk.

Layout: DATA_DIR/files/<2-hex-prefix-of-id>/<id>. The prefix spreads files over
directories; the id is a UUID we generate, never the client's filename. The database
stores only the metadata (path, sha256, size, owner); the sweeper unlinks the files
when their job is purged, so uploads are retained no longer than the retention window.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

CHUNK_SIZE = 1024 * 1024  # 1 MiB: uploads are streamed in pieces, never held in memory whole

INCOMING = "incoming"
FILES = "files"


class FileStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.incoming = self.root / INCOMING
        self.files = self.root / FILES

    def prepare(self) -> None:
        """Create the directory layout (called once at startup)."""
        for directory in (self.incoming, self.files):
            directory.mkdir(parents=True, exist_ok=True)

    def new_temp_path(self) -> Path:
        """A scratch file to stream into while the upload is validated."""
        self.incoming.mkdir(parents=True, exist_ok=True)
        return self.incoming / f"{uuid.uuid4().hex}.part"

    def keep(self, temp_path: Path, file_id: str | None = None) -> Path:
        """Move a validated upload into its final place; returns the DATA_DIR-relative path."""
        file_id = file_id or uuid.uuid4().hex
        destination = self.files / file_id[:2] / file_id
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(temp_path), str(destination))
        return destination.relative_to(self.root).as_posix()

    def discard(self, temp_path: Path) -> None:
        """Drop an upload that failed validation."""
        temp_path.unlink(missing_ok=True)

    def open(self, storage_path: str):
        """A file handle for reading a stored file back (streamed, not slurped)."""
        return (self.root / storage_path).open("rb")

    def unlink(self, storage_path: str) -> bool:
        """Remove one stored file; missing files are fine (already swept, or never written)."""
        path = self.root / storage_path
        try:
            # stay inside DATA_DIR even if a stored path were corrupted
            path.resolve().relative_to(self.root.resolve())
        except ValueError:
            return False
        existed = path.is_file()
        path.unlink(missing_ok=True)
        return existed

    def exists(self, storage_path: str) -> bool:
        return (self.root / storage_path).is_file()

    def path_of(self, storage_path: str) -> Path | None:
        """The absolute path of a stored file, if it exists inside DATA_DIR."""
        path = (self.root / storage_path).resolve()
        try:
            path.relative_to(self.root.resolve())
        except ValueError:
            return None
        return path if path.is_file() else None

    def remove_stale(self, *, keep: set[str], files_older_than: float, incoming_older_than: float, now: float) -> int:
        """Safety net for the retention promise: delete stored files no job refers to any more
        (e.g. a crash between deleting a job and removing its file) once they are older than
        ``files_older_than`` seconds, and abandoned partial uploads older than ``incoming_older_than``.
        Returns how many files were removed."""
        removed = 0
        for path in self.files.glob("*/*") if self.files.exists() else []:
            relative = path.relative_to(self.root).as_posix()
            if relative not in keep and path.is_file() and now - path.stat().st_mtime > files_older_than:
                path.unlink(missing_ok=True)
                removed += 1
        for path in self.incoming.glob("*.part") if self.incoming.exists() else []:
            if now - path.stat().st_mtime > incoming_older_than:
                path.unlink(missing_ok=True)
                removed += 1
        return removed


def is_uuid_hex(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True
