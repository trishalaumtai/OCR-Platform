"""Check the live connection end to end: python scripts/smoke_live.py [file ...]
Reads backend/.env (OCR_SERVICE_URL, OCR_SERVICE_API_KEY). Prints status only, never the key."""
import asyncio, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import Settings
from app.routes.health import probe_ocr_service
from app.schemas.platform import ExtractionGoal
from app.services.document_processing import build_job, run_job
from app.services.live_ocr import LiveOcrClient
from app.storage.connections import Database
from app.storage.documents import DocumentStore


async def main(files):
    s = Settings()
    print("mock mode:", s.ocr_mock_mode, "| url set:", s.live_service_configured, "| key set:", s.api_key_configured)
    print("service health:", await probe_ocr_service(s))
    client = LiveOcrClient(s)
    import tempfile
    import uuid
    from psycopg import sql
    # Throwaway schema in the configured database: the smoke script keeps nothing afterwards.
    database = Database(s.database_url, schema=f"smoke_{uuid.uuid4().hex[:12]}")
    store = DocumentStore(database, retention_seconds=s.retention_hours * 3600)
    store.prepare()
    for f in files:
        from app.services.file_service import validate_upload
        from app.storage.files import FileStore
        from fastapi import UploadFile
        import io
        up = UploadFile(file=io.BytesIO(Path(f).read_bytes()), filename=Path(f).name)
        with tempfile.TemporaryDirectory() as tmp:
            files_root = FileStore(Path(tmp))
            doc = await validate_upload(up, s.max_upload_bytes, files_root)
            stored_as = Path(doc.storage_path).relative_to(files_root.root).as_posix()
            job = build_job(
                store, client, doc, ExtractionGoal.editable_copy, "smoke-live",
                user_id="smoke-live", stored_as=stored_as, pages=1,
            )
            job["status"] = "processing"  # run it now, without the queue
            await store.create_job(job)
            out = await run_job(client, store, job, doc.storage_path)
        print(f, "->", out.status)
    database.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(database.schema)))
    database.close()


asyncio.run(main(sys.argv[1:]))
