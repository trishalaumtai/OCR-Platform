"""Where exports live on disk while they exist.

Layout under DATA_DIR/exports:

    <export_id>.zip        a finished background ZIP export (deleted with its export)
    <export_id>.zip.part   the ZIP while it is being built (renamed to .zip when complete)
    tmp/<random>.tmp       one document's export while it is generated: a single download (deleted
                           after it was sent) or one entry of a ZIP (deleted once copied into it)

Names are export ids and random hex, never the user's file names. The sweeper removes ZIPs whose
export is gone, partial ZIPs no export is building, and old scratch files (``remove_stale``).
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

EXPORTS = "exports"
TMP = "tmp"
_EXPORT_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


class ExportFiles:
    def __init__(self, data_dir: Path) -> None:
        self.root = Path(data_dir) / EXPORTS
        self.tmp = self.root / TMP

    def prepare(self) -> None:
        self.tmp.mkdir(parents=True, exist_ok=True)

    def new_temp_path(self) -> Path:
        self.tmp.mkdir(parents=True, exist_ok=True)
        return self.tmp / f"{uuid.uuid4().hex}.tmp"

    def zip_path(self, export_id: str) -> Path:
        if not _EXPORT_ID.fullmatch(export_id):
            raise ValueError("bad export id")
        return self.root / f"{export_id}.zip"

    def part_path(self, export_id: str) -> Path:
        return self.zip_path(export_id).with_name(f"{export_id}.zip.part")

    @staticmethod
    def discard(path: Path) -> bool:
        """Delete one file; missing is fine, and a file still open elsewhere (Windows) is left for
        the sweeper."""
        try:
            existed = path.is_file()
            path.unlink(missing_ok=True)
            return existed
        except OSError:
            return False

    def remove(self, export_id: str) -> int:
        """Delete an export's ZIP and partial ZIP; returns how many files went."""
        return sum(self.discard(path) for path in (self.zip_path(export_id), self.part_path(export_id)))

    def remove_partials(self) -> int:
        """Delete every partial ZIP and scratch file (at startup: nothing can be building yet)."""
        removed = sum(self.discard(path) for path in self.root.glob("*.zip.part")) if self.root.exists() else 0
        removed += sum(self.discard(path) for path in self.tmp.glob("*")) if self.tmp.exists() else 0
        return removed

    def remove_stale(self, *, states: dict[str, str], tmp_older_than: float, now: float, grace: float = 60) -> int:
        """Delete ZIPs of exports that no longer exist, partial ZIPs of exports not being built, and
        scratch files older than ``tmp_older_than`` seconds. Files changed in the last ``grace``
        seconds are left alone (an export may have started or finished since ``states`` was read).
        Returns how many files were removed."""
        if not self.root.exists():
            return 0
        removed = 0
        for path in self.root.iterdir():
            try:
                if not path.is_file() or now - path.stat().st_mtime <= grace:
                    continue
            except OSError:
                continue
            name = path.name
            if name.endswith(".zip.part"):
                keep = states.get(name[: -len(".zip.part")]) == "running"
            elif name.endswith(".zip"):
                keep = name[: -len(".zip")] in states
            else:
                keep = False  # nothing else belongs here
            if not keep:
                removed += self.discard(path)
        for path in self.tmp.glob("*") if self.tmp.exists() else []:
            try:
                old = now - path.stat().st_mtime > tmp_older_than
            except OSError:
                continue
            if old:
                removed += self.discard(path)
        return removed
