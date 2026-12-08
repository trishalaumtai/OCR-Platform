"""Upload validation and streaming to disk.

Uploads are streamed straight into DATA_DIR in 1 MiB chunks while they are validated:
the bytes are never held in memory whole, and a document that passes validation is
already where the platform stores it (the database records only metadata). Documents
that fail validation are deleted again immediately.

Validation is deliberately layered, cheapest check first:
1. the extension must be one the OCR service accepts (same list as ocr-service ``documents.py``);
2. the MIME type the browser declared must not contradict the extension. Browsers often
   send a generic ``application/octet-stream`` (or nothing) for BMP, TIFF and WebP, so
   generic types are allowed; only a *specific, different* type is rejected;
3. the file must be non-empty and under the size limit (rejected from the declared size
   when known, and otherwise while streaming in chunks, so we stop early);
4. the first bytes ("magic number") must match the format the extension claims,
   so a renamed ``.exe`` or ``.docx`` is rejected even if called ``scan.pdf``;
5. a few cheap structural checks catch truncated or fake files (e.g. a text file that
   happens to start with "BM").

While streaming we also compute the SHA-256 digest recorded in the files table.
We do *not* decode the document (that is the OCR service's job); a file that passes
these checks can still be rejected by the real service as undecodable.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from fastapi import UploadFile

from ..errors import PlatformError
from ..storage.files import CHUNK_SIZE, FileStore

# extension -> canonical format name. Mirrors SUPPORTED_EXTENSIONS in ocr-service-main/app/documents.py.
EXTENSION_FORMATS: dict[str, str] = {
    "pdf": "pdf",
    "jpg": "jpeg",
    "jpeg": "jpeg",
    "png": "png",
    "bmp": "bmp",
    "tif": "tiff",
    "tiff": "tiff",
    "webp": "webp",
}
SUPPORTED_EXTENSIONS: tuple[str, ...] = tuple(sorted(EXTENSION_FORMATS))

# The MIME type we forward to the OCR service for each detected format.
CANONICAL_MEDIA_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "webp": "image/webp",
}
# MIME types browsers and operating systems actually send for each format.
ACCEPTED_MEDIA_TYPES: dict[str, frozenset[str]] = {
    "pdf": frozenset({"application/pdf", "application/x-pdf", "application/acrobat"}),
    "jpeg": frozenset({"image/jpeg", "image/jpg", "image/pjpeg"}),
    "png": frozenset({"image/png", "image/x-png"}),
    "bmp": frozenset({"image/bmp", "image/x-bmp", "image/x-ms-bmp"}),
    "tiff": frozenset({"image/tiff", "image/tif", "image/x-tiff"}),
    "webp": frozenset({"image/webp"}),
}
# Sent when the browser does not know the type; they say nothing about the content.
GENERIC_MEDIA_TYPES: frozenset[str] = frozenset(
    {"", "application/octet-stream", "binary/octet-stream", "application/unknown", "application/binary"}
)

# Valid BMP info-header sizes (BITMAPCOREHEADER .. BITMAPV5HEADER).
_BMP_DIB_HEADER_SIZES = frozenset({12, 16, 40, 52, 56, 64, 108, 124})

log = logging.getLogger(__name__)

_MAX_FILENAME_LENGTH = 200


@dataclass(frozen=True)
class ValidatedDocument:
    filename: str  # sanitised; safe to display or forward
    extension: str
    detected_format: str
    content_type: str | None
    size_bytes: int = 0
    sha256: str = ""  # hex digest of the content; computed while streaming
    storage_path: str | None = None  # absolute path on disk; None for in-memory test documents
    # In-memory content: used only by tests and the smoke script. The production path
    # streams the upload to disk (see validate_upload) and reads it back in chunks.
    data: bytes = b""

    @property
    def media_type(self) -> str:
        """The correct MIME type for the detected content, whatever the browser claimed."""
        return CANONICAL_MEDIA_TYPES[self.detected_format]

    @contextmanager
    def open_content(self) -> Iterator[BinaryIO]:
        """The document's bytes as a stream, whether they live on disk or in memory."""
        if self.storage_path is not None:
            with open(self.storage_path, "rb") as handle:
                yield handle
        else:
            yield io.BytesIO(self.data)


def sanitize_filename(raw: str | None) -> str:
    """Keep only the base name, drop control characters and cap the length."""
    name = PurePosixPath((raw or "").replace("\\", "/")).name
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip()
    name = re.sub(r"\s+", " ", name)
    if len(name) > _MAX_FILENAME_LENGTH:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: _MAX_FILENAME_LENGTH - len(ext) - 1] + dot + ext) if dot else name[:_MAX_FILENAME_LENGTH]
    return name or "document"


def extension_of(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def sniff_format(head: bytes) -> str | None:
    """Identify the file format from its leading bytes, or None if unrecognised.

    ``head`` is the first chunk of the file (at least 1 KB when the file is that long).
    """
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:2] == b"BM":
        return "bmp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    # The PDF spec allows a little junk before the header; readers look in the first 1 KB.
    if b"%PDF-" in head[:1024]:
        return "pdf"
    return None


def structure_problem(fmt: str, head: bytes, size: int, has_objects: bool = True) -> str | None:
    """Cheap sanity checks beyond the magic number. Returns a reason, or None if the file looks intact.

    ``head`` is the file's first 1 KB; structural offsets all fall inside it. ``has_objects``
    is only meaningful for PDFs, whose "N 0 obj" markers can sit anywhere in the file and so
    are tracked while the stream is read.

    These catch truncated uploads and files that only *start* like a valid format. They do
    not prove the file decodes; only the OCR service can tell that.
    """
    if fmt == "png" and (size < 24 or head[12:16] != b"IHDR"):
        return "the PNG header is missing or incomplete"
    if fmt == "jpeg" and (size < 4 or head[3] < 0xC0):
        return "the JPEG header is incomplete"
    if fmt == "bmp" and (size < 26 or int.from_bytes(head[14:18], "little") not in _BMP_DIB_HEADER_SIZES):
        return "the BMP header is missing or incomplete"
    if fmt == "tiff" and size < 8:
        return "the TIFF header is incomplete"
    if fmt == "webp" and head[12:16] not in (b"VP8 ", b"VP8L", b"VP8X"):
        return "the WebP image data is missing"
    if fmt == "pdf" and not has_objects:
        # Every real PDF contains at least one "N 0 obj" object; a bare "%PDF-" header does not.
        return "the PDF contains no objects"
    return None


def _limit_mb(max_bytes: int) -> str:
    return f"{max_bytes / (1024 * 1024):g} MB"


def _too_large(max_bytes: int) -> PlatformError:
    return PlatformError(
        413, "file_too_large", f"The selected file exceeds the maximum allowed size of {_limit_mb(max_bytes)}."
    )


def check_extension(filename: str) -> str:
    extension = extension_of(filename)
    if extension not in EXTENSION_FORMATS:
        shown = f"'.{extension}'" if extension else "a file without an extension"
        raise PlatformError(
            422,
            "unsupported_file_type",
            f"This file format ({shown}) is not supported. Please choose a PDF or an image: "
            + ", ".join("." + e for e in SUPPORTED_EXTENSIONS)
            + ".",
        )
    return extension


def check_media_type(content_type: str | None, extension: str) -> None:
    """Reject only a specific declared type that contradicts the extension (e.g. a .pdf sent as text/html)."""
    declared = (content_type or "").split(";", 1)[0].strip().lower()
    if declared in GENERIC_MEDIA_TYPES or declared in ACCEPTED_MEDIA_TYPES[EXTENSION_FORMATS[extension]]:
        return
    raise PlatformError(
        422,
        "media_type_mismatch",
        f"This file format is not supported: the file is labelled '{declared}', "
        f"which does not match its '.{extension}' extension.",
    )


async def validate_upload(
    upload: UploadFile, max_bytes: int, store: FileStore
) -> ValidatedDocument:
    """Stream the upload into DATA_DIR while validating it; returns the stored document.

    The file is written to a scratch path first and only moved into place once every
    check has passed, so DATA_DIR never keeps rejected content.
    """
    filename = sanitize_filename(upload.filename)
    # Cheap checks first, before reading the body.
    extension = check_extension(filename)
    check_media_type(upload.content_type, extension)
    # Starlette knows the size once the multipart body is parsed (large uploads are spooled
    # to a temporary file, not RAM), so an oversized file is rejected without streaming it.
    if upload.size is not None and upload.size > max_bytes:
        raise _too_large(max_bytes)

    temp_path = store.new_temp_path()
    try:
        facts = await _stream_to_store(upload, temp_path, max_bytes)
        if facts.size == 0:
            raise PlatformError(422, "empty_file", "The selected file is empty.")

        expected = EXTENSION_FORMATS[extension]
        detected = sniff_format(facts.head)
        if detected != expected:
            found = (
                f"it looks like a {detected.upper()} file" if detected else "it is not a recognised document or image"
            )
            raise PlatformError(
                422,
                "file_content_mismatch",
                f"The document could not be opened: its content does not match the '.{extension}' extension ({found}).",
            )
        problem = structure_problem(detected, facts.head, facts.size, facts.has_objects)
        if problem:
            log.info(
                "upload rejected as damaged", extra={"format": detected, "reason": problem, "size_bytes": facts.size}
            )
            raise PlatformError(
                422,
                "file_damaged",
                f"The document could not be opened: {problem}. The file may be damaged or only partly uploaded.",
            )
        storage_path = store.keep(temp_path)
    except BaseException:
        store.discard(temp_path)
        raise
    return ValidatedDocument(
        filename=filename,
        extension=extension,
        detected_format=detected,
        content_type=upload.content_type,
        size_bytes=facts.size,
        sha256=facts.sha256.hexdigest(),
        storage_path=str(store.root / storage_path),
    )


@dataclass
class _StreamFacts:
    """What the streaming read learned: size, digest, first 1 KB, and PDF object presence."""

    size: int = 0
    sha256: "hashlib._Hash" = None  # type: ignore[assignment]
    head: bytes = b""
    has_objects: bool = False


async def _stream_to_store(upload: UploadFile, temp_path: Path, max_bytes: int) -> _StreamFacts:
    """Write the upload to ``temp_path`` in chunks, enforcing the size limit as we go."""
    facts = _StreamFacts(sha256=hashlib.sha256())
    tail = b""  # last few bytes seen, so a marker split across chunks is still found
    with temp_path.open("wb") as out:
        while chunk := await upload.read(CHUNK_SIZE):
            facts.size += len(chunk)
            if facts.size > max_bytes:
                raise _too_large(max_bytes)
            facts.sha256.update(chunk)
            if len(facts.head) < 1024:
                facts.head = (facts.head + chunk)[:1024]
            window = tail + chunk
            if not facts.has_objects and b"obj" in window:
                facts.has_objects = True
            tail = window[-3:]
            out.write(chunk)
    return facts
