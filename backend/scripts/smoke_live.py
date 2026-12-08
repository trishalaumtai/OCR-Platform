"""Check the live connection end to end: python scripts/smoke_live.py [file ...]
Reads backend/.env (OCR_SERVICE_URL, OCR_SERVICE_API_KEY). Prints status only, never the key."""
import asyncio, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import Settings
from app.db.database import Database
from app.db.repository import UserRepository
from app.routes.health import probe_ocr_service
from app.schemas.platform import ExtractionGoal
from app.services.document_processing import process_document
from app.services.file_service import ValidatedDocument  # noqa: F401
from app.services.live_ocr import LiveOcrClient
from app.services.processing_policy import resolve_options


async def main(files):
    s = Settings()
    print("mock mode:", s.ocr_mock_mode, "| url set:", s.live_service_configured, "| key set:", s.api_key_configured)
    print("service health:", await probe_ocr_service(s))
    client = LiveOcrClient(s)
    # Throwaway in-memory database: the smoke script stores nothing anywhere else.
    database = Database(s.model_copy(update={"database_url": "sqlite+aiosqlite:///:memory:"}))
    repository = UserRepository(database.session_factory, retention_seconds=s.retention_hours * 3600)
    user = await repository.ensure_user("smoke-live")
    for f in files:
        from app.services.file_service import validate_upload
        from app.storage.files import FileStore
        from fastapi import UploadFile
        import io
        import tempfile
        up = UploadFile(file=io.BytesIO(Path(f).read_bytes()), filename=Path(f).name)
        with tempfile.TemporaryDirectory() as tmp:
            doc = await validate_upload(up, s.max_upload_bytes, FileStore(Path(tmp)))
            out = await process_document(client, doc, ExtractionGoal.editable_copy, repository, user.id)
        print(f, "->", type(out).__name__, getattr(out, "status", ""))
    await database.dispose()


asyncio.run(main(sys.argv[1:]))
