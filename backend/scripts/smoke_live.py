"""Check the live connection end to end: python scripts/smoke_live.py [file ...]
Reads backend/.env (OCR_SERVICE_URL, OCR_SERVICE_API_KEY). Prints status only, never the key."""
import asyncio, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import Settings
from app.routes.health import probe_ocr_service
from app.schemas.platform import ExtractionGoal
from app.services.document_processing import JobRegistry, process_document
from app.services.file_service import ValidatedDocument  # noqa: F401
from app.services.live_ocr import LiveOcrClient
from app.services.processing_policy import resolve_options


async def main(files):
    s = Settings()
    print("mock mode:", s.ocr_mock_mode, "| url set:", s.live_service_configured, "| key set:", s.api_key_configured)
    print("service health:", await probe_ocr_service(s))
    client = LiveOcrClient(s)
    for f in files:
        from app.services.file_service import validate_upload
        from fastapi import UploadFile
        import io
        up = UploadFile(file=io.BytesIO(Path(f).read_bytes()), filename=Path(f).name)
        doc = await validate_upload(up, s.max_upload_bytes)
        out = await process_document(client, doc, ExtractionGoal.editable_copy, None, None, JobRegistry())
        print(f, "->", type(out).__name__, getattr(out, "status", ""))


asyncio.run(main(sys.argv[1:]))
