"""Opening password-protected PDFs with the password the user typed.

The OCR service has no password option (its contract takes the file and processing options only),
so the platform unlocks the PDF itself and stores and sends the unlocked copy. Only PDFs that
actually need a password are touched:

- not encrypted, or protected only against editing/printing (opens with an empty password):
  unchanged, and any password sent with it is ignored;
- needs a password and none was given: 422 ``pdf_password_required``;
- the password does not open it: 422 ``pdf_password_incorrect``;
- it opens: the stored file is replaced by an unlocked copy (same pages, no encryption), so the
  preview, retries and exports work without asking again.

The password is used only in memory for this one request: it is never stored, logged, put in an
error message or sent to the OCR service or the AI model.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from dataclasses import replace
from pathlib import Path

from ..errors import PlatformError
from .file_service import ValidatedDocument

log = logging.getLogger(__name__)

MAX_PASSWORD_CHARS = 1024

PASSWORD_REQUIRED = PlatformError(
    422,
    "pdf_password_required",
    "This PDF is protected with a password. Enter the PDF's password to process it.",
)
PASSWORD_INCORRECT = PlatformError(
    422,
    "pdf_password_incorrect",
    "That password does not open this PDF. Check it and try again.",
)
UNREADABLE = PlatformError(
    422,
    "file_damaged",
    "The document could not be opened: this protected PDF could not be unlocked. The file may be damaged.",
)


async def unlock_if_needed(document: ValidatedDocument, password: str | None) -> ValidatedDocument:
    """``document`` itself when nothing needs unlocking, else the same document now unlocked."""
    if document.detected_format != "pdf":
        return document
    return await asyncio.to_thread(_unlock, document, password or "")


def _unlock(document: ValidatedDocument, password: str) -> ValidatedDocument:
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import DependencyError, PdfReadError

    path = Path(document.storage_path)
    try:
        reader = PdfReader(path, strict=False)
        if not reader.is_encrypted or reader.decrypt(""):
            return document  # not protected, or only against editing: nothing to unlock
    except (DependencyError, PdfReadError, ValueError, KeyError, TypeError, OSError):
        # Not readable at all: not ours to judge here; the page count refuses it as before.
        return document
    try:
        if not password:
            raise PASSWORD_REQUIRED
        if not reader.decrypt(password):
            log.info("pdf password rejected")
            raise PASSWORD_INCORRECT
        writer = PdfWriter(clone_from=reader)
        unlocked = path.with_name(path.name + ".unlocked")
        try:
            with unlocked.open("wb") as out:
                writer.write(out)
            os.replace(unlocked, path)  # same place, so the job's stored_as stays valid
        finally:
            unlocked.unlink(missing_ok=True)
    except PlatformError:
        raise
    except (DependencyError, PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        log.info("pdf unlock failed", extra={"error": type(exc).__name__})
        raise UNREADABLE from None
    finally:
        password = ""  # noqa: F841  (drop the reference as soon as possible)

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    log.info("pdf unlocked")
    return replace(document, size_bytes=path.stat().st_size, sha256=digest.hexdigest())
