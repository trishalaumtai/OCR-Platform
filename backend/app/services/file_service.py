"""Upload reading and validation. Uploaded documents are kept in memory only and never written to disk by us.

Validation is deliberately layered:
1. the extension must be one the OCR service accepts (same list as ocr-service ``documents.py``);
2. the file must be non-empty and under the size limit (read in chunks so we stop early);
3. the first bytes ("magic number") must match the format the extension claims,
   so a renamed ``.exe`` or ``.docx`` is rejected even if called ``scan.pdf``.

We do *not* decode the document (that is the OCR service's job); a file that passes
these checks can still be rejected by the real service as undecodable.
"""

from __future__ import annotations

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


async def read_upload_limited(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while chunk := await upload.read(_READ_CHUNK):
        size += len(chunk)
        if size > max_bytes:
            raise PlatformError(
                413, "file_too_large", f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit."
            )
        chunks.append(chunk)
    return b"".join(chunks)


def check_extension(filename: str) -> str:
    extension = extension_of(filename)
    if extension not in EXTENSION_FORMATS:
        shown = f"'.{extension}'" if extension else "files without an extension"
        raise PlatformError(
            422,
            "unsupported_file_type",
            f"Unsupported file type {shown}. Accepted: " + ", ".join("." + e for e in SUPPORTED_EXTENSIONS) + ".",
        )
    return extension


async def validate_upload(upload: UploadFile, max_bytes: int) -> ValidatedDocument:
    filename = sanitize_filename(upload.filename)
    extension = check_extension(filename)  # cheap check first, before reading the body
    data = await read_upload_limited(upload, max_bytes)
    if not data:
        raise PlatformError(422, "empty_file", "The uploaded file is empty.")

    expected = EXTENSION_FORMATS[extension]
    detected = sniff_format(data)
    if detected != expected:
        found = f"looks like {detected.upper()}" if detected else "is not a recognised document or image format"
        raise PlatformError(
            422,
            "file_content_mismatch",
            f"The file's content does not match its '.{extension}' extension (it {found}).",
        )
    return ValidatedDocument(
        filename=filename,
        extension=extension,
        detected_format=detected,
        content_type=upload.content_type,
        data=data,
    )
