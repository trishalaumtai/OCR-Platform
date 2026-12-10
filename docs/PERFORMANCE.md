# Performance: uploads, the job queue and batches

> **All numbers here were measured with MOCK OCR.** They show how the *platform* behaves (upload
> checks, queue, dispatcher, database, memory). They say **nothing** about real OCR speed, which
> depends on the OCR service and its GPU. Real-service measurements are still to be done (see the end).

Script: `backend/scripts/perf_batches.py` (`cd backend && .venv/bin/python -m scripts.perf_batches`).
It starts its own uvicorn on a free port with a temporary `DATA_DIR`, signs in test accounts, runs
every scenario and prints the table below. It never touches `backend/data` or a running backend.

## Setup

| Item | Value |
|---|---|
| Limits | `MAX_FILE_SIZE_MB=50`, `MAX_BATCH_SIZE_MB=500` (the defaults since 10 December; first measured at 25/250 with the same results) |
| Machine | Apple M4, 16 GB, macOS; backend and load generator on the same machine |
| Backend | one uvicorn process, `OCR_MOCK_MODE=true`, `APP_ENV=development` |
| Mock processing time | `OCR_MOCK_DELAY_SECONDS=1.0` **per document, whatever its page count** |
| Caps | `MAX_CONCURRENT_JOBS_PER_USER=2`, `OCR_MAX_ACTIVE_JOBS_GLOBAL=4`, `MAX_CONCURRENT_UPLOADS=2` |
| Limits raised for the test only | daily page quota, rate limits, `MAX_QUEUED_JOBS_PER_USER=200` |
| Test files | generated PDFs with N pages; mixed set also has PNG/JPEG/TIFF and files up to 20 MB |

Definitions:
- **Acceptance**: time from sending the upload to the `202` answer (file streamed, validated, pages
  counted, job stored).
- **Queue wait**: `started_at − queued_at` of each job.
- **Processing**: `completed_at − started_at` (here ≈ the 1 s mock delay).
- **Total**: first upload sent → last document finished.
- **Peak RSS**: highest resident memory of the backend process during the scenario.
- **/health**: `GET /api/health` sampled during the scenario (is the server still responsive?).

## Results

| Scenario | Docs | Pages | Done / failed | Acceptance ms p50 / p95 / max | Queue wait s p50 / max | Processing s p50 / max | Total s | Peak RSS MB | /health ms p50 / p95 / max |
|---|---|---|---|---|---|---|---|---|---|
| 1 × 50 pages | 1 | 50 | 1 / 0 | 56 / 56 / 56 | 0.0 / 0.0 | 1.0 / 1.0 | 1.10 | 142 | 2.7 / 4.3 / 4.3 |
| 5 × 50 pages | 5 | 250 | 5 / 0 | 12.7 / 15.9 / 15.9 | 1.0 / 2.0 | 1.0 / 1.0 | 3.13 | 143 | 3.2 / 4.3 / 6.4 |
| 10 × 50 pages | 10 | 500 | 10 / 0 | 10.5 / 15.7 / 15.7 | 2.0 / 4.0 | 1.0 / 1.0 | 5.23 | 144 | 3.4 / 4.1 / 6.5 |
| 10 mixed (1–50 pages, up to 20 MB, images) | 10 | 143 | 10 / 0 | 9.3 / 115 / 115 | 2.0 / 3.9 | 1.0 / 1.0 | 5.07 | 183 | 3.3 / 3.9 / 6.2 |
| 4 users × 5 docs × 20 pages, at once | 20 | 400 | 20 / 0 | 24.2 / 117 / 117 | 2.0 / 5.0 | 1.0 / 1.0 | 6.10 | 183 | 3.4 / 4.0 / 12.3 |

What this shows:
- Uploads are accepted in ~10–25 ms; the 115–117 ms maxima are the 20 MB files (streaming to disk).
  The first upload of a run (56 ms) includes warm-up.
- Queue waits follow the caps exactly: 2 at a time per user means 10 documents finish in 5 rounds
  (≈ 5 s with a 1 s mock). With 4 users the global cap of 4 is the limit: 20 documents in 5–6 s.
- Memory stays flat with page count (the file is streamed, not held in memory); the jump to ~183 MB
  comes from the large mixed files and Pillow.
- The server stays responsive: `/health` never went above 13 ms during any scenario.

## Invalid files and limits

All refused before any job was created or any page charged:

| Case | Answer | Time |
|---|---|---|
| Corrupt PDF | `422 file_damaged` | 6.4 ms |
| `.exe` renamed to `.pdf` | `422 file_content_mismatch` | 3.6 ms |
| Damaged PNG | `422 file_damaged` | 3.1 ms |
| Empty file | `422 empty_file` | 3.0 ms |
| 51-page PDF | `422 too_many_pages` | 6.2 ms |
| 51 MB file | `413 file_too_large`, sent **before the body was read** (connection then closed) | 1.6 ms |
| Decompression bomb (PNG header claiming 100 000 × 100 000) | `422 image_too_large`, never decoded | 5.3 ms |
| 11th document added to a batch | `422 batch_limit_exceeded` | — |
| Batch created with 11 planned documents | `422 batch_limit_exceeded` | — |

## Recovery

**Browser refresh during processing** (6 documents in a batch): reloading the batch took 52.8 ms
and showed all 6 (4 queued, 2 processing). All 6 finished without the browser doing anything.

**Backend killed (SIGKILL) during processing** (8 documents: 6 queued, 2 processing):
- the new backend was answering 0.59 s after start;
- the 6 queued documents were processed normally;
- the 2 that were being processed were marked failed (`job_interrupted`), **not re-sent** (attempts
  stayed 1), and can be retried by the user once the request limit has passed;
- pages charged: 40 before the kill, 40 after. Nothing was charged twice.

## Bottlenecks and limits found

1. **One process.** The queue, the dispatcher and the upload gate live in one uvicorn process, and
   the process lock refuses a second one. This is enough for a small team; more needs a shared queue.
2. **The OCR service will be the real bottleneck.** With mock OCR, total time is simply
   *rounds × mock delay*. With the real service, processing time grows with pages and the global cap
   (4) should be set to what the GPU can run in parallel.
3. **Mock delay ignores page count**, so these numbers cannot predict real batch times.
4. **SQLite writes are serialised.** Fine at these volumes (acceptance stayed ~10–25 ms with 20 parallel
   uploads); a busier deployment would move to Postgres.
5. **A crash leaves slots held** for `OCR_REQUEST_TIMEOUT + 60 s` (by design: the service may still
   be working). During that time those slots reduce the global capacity.
6. **The 413 for an oversized upload closes the connection**; some clients report this as a network
   error instead of showing the 413. The browser checks size first, so users normally never hit it.

## Still to measure (real OCR)

- Seconds per page for each goal on the real service, and how many documents it can run at once.
- Behaviour when the service is slow or restarts during a batch.
- Memory and time of the real service for 50-page documents.
