"""The platform's own copies of the picture crops in a result.

The OCR service keeps a job's pictures only for a while (OCR_JOB_TTL_SECONDS, one hour on the
server, and never across a restart), but a document stays for the whole retention window. So when
a job finishes, its pictures are copied into the database (``document_media``, deleted with the
document), and the review page and the exports read the copy. A picture that could not be copied
is still asked from the OCR service, and kept once it arrives.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from .media import parse_image_url

if TYPE_CHECKING:
    from ..storage.documents import DocumentStore
    from .ocr_client import OcrClient

log = logging.getLogger(__name__)

FETCHES_AT_ONCE = 4
MAX_PICTURES = 500


def picture_files(result: dict, media_job: str | None) -> list[str]:
    """The file names of the result's pictures served for ``media_job`` (each once, in order)."""
    names: list[str] = []
    for page in result.get("pages") or []:
        for element in page.get("elements") or []:
            if element.get("type") != "Picture":
                continue
            parsed = parse_image_url(element.get("image_url"))
            if parsed and parsed[0] == media_job and parsed[1] not in names:
                names.append(parsed[1])
    return names[:MAX_PICTURES]


async def copy_pictures(client: OcrClient, store: DocumentStore, document_id: str, result: dict, media_job: str | None) -> int:
    """Copy every picture of a finished result; returns how many were copied. Never raises (a
    picture that cannot be copied now is fetched again when it is first shown)."""
    names = picture_files(result, media_job)
    if not names or not media_job:
        return 0
    gate = asyncio.Semaphore(FETCHES_AT_ONCE)
    copied = 0

    async def copy(name: str) -> None:
        nonlocal copied
        async with gate:
            try:
                data = await client.fetch_media(media_job, name)
                await store.save_media(document_id, media_job, name, data)
                copied += 1
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 (a picture never stops a job from finishing)
                log.info("picture not copied", extra={"job_id": document_id, "error": type(error).__name__})

    await asyncio.gather(*(copy(name) for name in names))
    return copied


async def picture(client: OcrClient, store: DocumentStore, document_id: str, media_job: str, filename: str) -> bytes:
    """One picture: the platform's copy, else from the OCR service (and then kept). Raises the
    service's PlatformError (404 media_not_found) when neither has it."""
    data = await store.get_media(document_id, media_job, filename)
    if data is not None:
        return data
    data = await client.fetch_media(media_job, filename)
    try:
        await store.save_media(document_id, media_job, filename, data)
    except Exception as error:  # noqa: BLE001 (the document may have just been deleted)
        log.info("picture not kept", extra={"job_id": document_id, "error": type(error).__name__})
    return data
