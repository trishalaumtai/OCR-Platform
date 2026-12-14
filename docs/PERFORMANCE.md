# Performance: uploads, the job queue and batches

> **All numbers here were measured with a stand-in for the OCR service** (the former in-process mock
> mode, 1 s per document). They show how the *platform* behaves (upload checks, queue, dispatcher,
> database, memory). They say **nothing** about real OCR speed, which depends on the OCR service and
> its GPU. Real-service measurements are still to be done (see the end). The document-comparison
> timings (Priority 2) involve no OCR at all; they are platform CPU time on synthetic documents.

Script: `backend/scripts/perf_batches.py` (`cd backend && .venv/bin/python -m scripts.perf_batches`).
It starts the test-only fake OCR service (`python -m tests.fakes.serve`, 1 s per document) and its own
uvicorn pointed at it, each on a free port, with a temporary `DATA_DIR`; signs in test accounts, runs
every scenario and prints the table below. It never touches `backend/data` or a running backend.
Since mock mode was removed (11 December 2026) the stand-in answers over HTTP instead of in-process;
the table below has not been re-measured with it.

## Setup

| Item | Value |
|---|---|
| Limits | `MAX_FILE_SIZE_MB=50`, `MAX_BATCH_SIZE_MB=500` (the defaults since 10 December; first measured at 25/250 with the same results) |
| Machine | Apple M4, 16 GB, macOS; backend and load generator on the same machine |
| Backend | one uvicorn process, `APP_ENV=development` (measured with the former `OCR_MOCK_MODE=true`) |
| Database | PostgreSQL 17 on the same machine (Homebrew), a throwaway schema per run |
| Stand-in processing time | 1.0 s **per document, whatever its page count** (then `OCR_MOCK_DELAY_SECONDS=1.0`; now the fake's `--ocr-delay 1.0`) |
| Caps | `MAX_CONCURRENT_JOBS_PER_USER=2`, `OCR_MAX_ACTIVE_JOBS_GLOBAL=4`, `MAX_CONCURRENT_UPLOADS=2` |
| Limits raised for the test only | daily page quota, rate limits, `MAX_QUEUED_JOBS_PER_USER=200` |
| Test files | generated PDFs with N pages; mixed set also has PNG/JPEG/TIFF and files up to 20 MB |

Definitions:
- **Acceptance**: time from sending the upload to the `202` answer (file streamed, validated, pages
  counted, job stored).
- **Queue wait**: `started_at − queued_at` of each job.
- **Processing**: `completed_at − started_at` (here ≈ the 1 s stand-in delay).
- **Total**: first upload sent → last document finished.
- **Peak RSS**: highest resident memory of the backend process during the scenario.
- **/health**: `GET /api/health` sampled during the scenario (is the server still responsive?).

## Results

| Scenario | Docs | Pages | Done / failed | Acceptance ms p50 / p95 / max | Queue wait s p50 / max | Processing s p50 / max | Total s | Peak RSS MB | /health ms p50 / p95 / max |
|---|---|---|---|---|---|---|---|---|---|
| 1 × 50 pages | 1 | 50 | 1 / 0 | 79 / 79 / 79 | 0.0 / 0.0 | 1.0 / 1.0 | 1.16 | 151 | 2.7 / 5.0 / 5.0 |
| 5 × 50 pages | 5 | 250 | 5 / 0 | 18.6 / 26.9 / 26.9 | 1.0 / 2.0 | 1.0 / 1.0 | 3.22 | 152 | 2.9 / 4.9 / 5.1 |
| 10 × 50 pages | 10 | 500 | 10 / 0 | 24.4 / 41.4 / 41.4 | 2.0 / 4.0 | 1.0 / 1.0 | 5.16 | 143 | 2.8 / 6.5 / 10.4 |
| 10 mixed (1–50 pages, up to 20 MB, images) | 10 | 143 | 10 / 0 | 20.9 / 143 / 143 | 1.9 / 3.9 | 1.0 / 1.0 | 5.21 | 164 | 2.8 / 4.4 / 5.1 |
| 4 users × 5 docs × 20 pages, at once | 20 | 400 | 20 / 0 | 43.0 / 64.7 / 64.7 | 2.0 / 4.0 | 1.0 / 1.0 | 5.21 | 183 | 2.8 / 4.5 / 5.4 |

With **SQLite** (the earlier storage, same limits) acceptance was about half as long (p50 9–24 ms),
because every check was a local file access instead of a round trip to the database server; queue
waits, totals and memory were the same.

What this shows:
- Uploads are accepted in ~20–45 ms; the 143 ms maximum are the 20 MB files (streaming to disk).
  The first upload of a run (79 ms) includes warm-up.
- Queue waits follow the caps exactly: 2 at a time per user means 10 documents finish in 5 rounds
  (≈ 5 s with a 1 s stand-in). With 4 users the global cap of 4 is the limit: 20 documents in ≈ 5 s.
- Memory stays flat with page count (the file is streamed, not held in memory); the rise to ~164–183 MB
  comes from the large mixed files and Pillow.
- The server stays responsive: `/health` never went above 11 ms during any scenario.

## Invalid files and limits

All refused before any job was created or any page charged:

| Case | Answer | Time |
|---|---|---|
| Corrupt PDF | `422 file_damaged` | 8.3 ms |
| `.exe` renamed to `.pdf` | `422 file_content_mismatch` | 6.7 ms |
| Damaged PNG | `422 file_damaged` | 9.6 ms |
| Empty file | `422 empty_file` | 13.1 ms |
| 51-page PDF | `422 too_many_pages` | 9.5 ms |
| 51 MB file | `413 file_too_large`, sent **before the body was read** (connection then closed) | 1.7 ms |
| Decompression bomb (PNG header claiming 100 000 × 100 000) | `422 image_too_large`, never decoded | 11.1 ms |
| 11th document added to a batch | `422 batch_limit_exceeded` | — |
| Batch created with 11 planned documents | `422 batch_limit_exceeded` | — |

## Recovery

**Browser refresh during processing** (6 documents in a batch): reloading the batch took 66.3 ms
and showed all 6 (4 queued, 2 processing). All 6 finished without the browser doing anything.

**Backend killed (SIGKILL) during processing** (8 documents: 6 queued, 2 processing):
- the new backend was answering 0.58 s after start (the killed process's database lock is released when its connection drops);
- the 6 queued documents were processed normally;
- the 2 that were being processed were marked failed (`job_interrupted`), **not re-sent** (attempts
  stayed 1), and can be retried by the user once the request limit has passed;
- pages charged: 40 before the kill, 40 after. Nothing was charged twice.

## Bottlenecks and limits found

1. **One process.** The queue, the dispatcher and the upload gate live in one uvicorn process, and
   the process lock refuses a second one. This is enough for a small team; more needs a shared queue.
2. **The OCR service will be the real bottleneck.** With the stand-in, total time is simply
   *rounds × its fixed delay*. With the real service, processing time grows with pages and the global cap
   (4) should be set to what the GPU can run in parallel.
3. **The stand-in's delay ignores page count**, so these numbers cannot predict real batch times.
4. **Database round trips.** Each upload makes several small queries to PostgreSQL (sign-in, rate
   limits, the reservation transaction), so acceptance is ~20–45 ms instead of ~10–25 ms with SQLite.
   Still far below what users notice; a database on another machine would add its network latency
   per query.
5. **A crash leaves slots held** for `OCR_REQUEST_TIMEOUT + 60 s` (by design: the service may still
   be working). During that time those slots reduce the global capacity.
6. **The 413 for an oversized upload closes the connection**; some clients report this as a network
   error instead of showing the 413. The browser checks size first, so users normally never hit it.

## Document comparison (Priority 2, 14 December 2026)

`POST /api/ocr/compare` is pure CPU work on the backend (`services/compare.py`, run in a worker
thread). It was timed on the Windows development machine with synthetic generated documents, not
real ones and not through the OCR service. Seconds per comparison:

| Lines per document | 5% of lines edited | Identical | All lines different |
|---|---|---|---|
| 10,000 | 0.34 | 0.15 | 1.2 |
| 20,000 (the cap per side) | 0.46 | 0.27 | 2.1 |

**Many repeated lines** (the same lines occurring many times in both documents): 0.23 s at 10,000
lines and 1.0 s at 20,000 lines, after a guard was added (`MAX_MATCH_WORK` / `FREQUENT` in
`compare.py`: past about 2,000,000 estimated match steps, lines repeated more than 50 times in the
second document no longer anchor the diff). Before the guard this case took 7.8 s.

What this means:
- A comparison of two very long, completely different documents is the slowest case (about 2 s at
  the cap). Requests share the per-user download rate limit (`EXPORT_RATE_LIMIT_PER_MINUTE`), which
  bounds how often one user can start this work; there is no separate concurrency cap.
- Above 20,000 lines per side the comparison is cut and marked `truncated`, so the cost does not grow
  further.
- Measured on the development machine only; the deployment server has not been measured.

## Still to measure (real OCR)

- Seconds per page for each goal on the real service, and how many documents it can run at once.
- Behaviour when the service is slow or restarts during a batch.
- Memory and time of the real service for 50-page documents.
