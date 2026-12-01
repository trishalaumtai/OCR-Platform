"""Upload reading and validation. Uploaded documents are kept in memory only and never written to disk by us.

Validation is deliberately layered, cheapest check first:
1. the extension must be one the OCR service accepts (same list as ocr-service ``documents.py``);
2. the MIME type the browser declared must not contradict the extension. Browsers often
   send a generic ``application/octet-stream`` (or nothing) for BMP, TIFF and WebP, so
   generic types are allowed; only a *specific, different* type is rejected;
3. the file must be non-empty and under the size limit (rejected from the declared size
   when known, and otherwise while reading in chunks, so we stop early);
4. the first bytes ("magic number") must match the format the extension claims,
   so a renamed ``.exe`` or ``.docx`` is rejected even if called ``scan.pdf``;
5. a few cheap structural checks catch truncated or fake files (e.g. a text file that
   happens to start with "BM").

We do *not* decode the document (that is the OCR service's job); a file that passes
these checks can still be rejected by the real service as undecodable.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath

from fastapi import UploadFile

from ..errors import PlatformError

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

_READ_CHUNK = 1024 * 1024
_MAX_FILENAME_LENGTH = 200


@dataclass(frozen=True)
class ValidatedDocument:
    filename: str  # sanitised; safe to display or forward
    extension: str
    detected_format: str
    content_type: str | None
    data: bytes

    @property
    def size_bytes(self) -> int:
        return len(self.data)

    @property
    def media_type(self) -> str:
        """The correct MIME type for the detected content, whatever the browser claimed."""
        return CANONICAL_MEDIA_TYPES[self.detected_format]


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


def sniff_format(data: bytes) -> str | None:
    """Identify the file format from its leading bytes, or None if unrecognised."""
    head = data[:16]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"BM"):
        return "bmp"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    # The PDF spec allows a little junk before the header; readers look in the first 1 KB.
    if b"%PDF-" in data[:1024]:
        return "pdf"
    return None


def structure_problem(fmt: str, data: bytes) -> str | None:
    """Cheap sanity checks beyond the magic number. Returns a reason, or None if the file looks intact.

    These catch truncated uploads and files that only *start* like a valid format. They do
    not prove the file decodes; only the OCR service can tell that.
    """
    if fmt == "png" and (len(data) < 24 or data[12:16] != b"IHDR"):
        return "the PNG header is missing or incomplete"
    if fmt == "jpeg" and (len(data) < 4 or data[3] < 0xC0):
        return "the JPEG header is incomplete"
    if fmt == "bmp" and (len(data) < 26 or int.from_bytes(data[14:18], "little") not in _BMP_DIB_HEADER_SIZES):
        return "the BMP header is missing or incomplete"
    if fmt == "tiff" and len(data) < 8:
        return "the TIFF header is incomplete"
    if fmt == "webp" and data[12:16] not in (b"VP8 ", b"VP8L", b"VP8X"):
        return "the WebP image data is missing"
    if fmt == "pdf" and b"obj" not in data:
        # Every real PDF contains at least one "N 0 obj" object; a bare "%PDF-" header does not.
        return "the PDF contains no objects"
    return None


def _limit_mb(max_bytes: int) -> str:
    return f"{max_bytes / (1024 * 1024):g} MB"


def _too_large(max_bytes: int) -> PlatformError:
    return PlatformError(
        413, "file_too_large", f"The selected file exceeds the maximum allowed size of {_limit_mb(max_bytes)}."
    )


async def read_upload_limited(upload: UploadFile, max_bytes: int) -> bytes:
    # Starlette knows the size once the multipart body is parsed (large uploads are spooled
    # to a temporary file, not RAM), so an oversized file is rejected without reading it.
    if upload.size is not None and upload.size > max_bytes:
        raise _too_large(max_bytes)
    chunks: list[bytes] = []
    size = 0
    while chunk := await upload.read(_READ_CHUNK):
        size += len(chunk)
        if size > max_bytes:
            raise _too_large(max_bytes)
        chunks.append(chunk)
    return b"".join(chunks)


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


async def validate_upload(upload: UploadFile, max_bytes: int) -> ValidatedDocument:
    filename = sanitize_filename(upload.filename)
    # Cheap checks first, before reading the body.
    extension = check_extension(filename)
    check_media_type(upload.content_type, extension)
    data = await read_upload_limited(upload, max_bytes)
    if not data:
        raise PlatformError(422, "empty_file", "The selected file is empty.")

    expected = EXTENSION_FORMATS[extension]
    detected = sniff_format(data)
    if detected != expected:
        found = f"it looks like a {detected.upper()} file" if detected else "it is not a recognised document or image"
        raise PlatformError(
            422,
            "file_content_mismatch",
            f"The document could not be opened: its content does not match the '.{extension}' extension ({found}).",
        )
    problem = structure_problem(detected, data)
    if problem:
        log.info("upload rejected as damaged", extra={"format": detected, "reason": problem, "size_bytes": len(data)})
        raise PlatformError(
            422,
            "file_damaged",
            f"The document could not be opened: {problem}. The file may be damaged or only partly uploaded.",
        )
    return ValidatedDocument(
        filename=filename,
        extension=extension,
        detected_format=detected,
        content_type=upload.content_type,
        data=data,
    )
