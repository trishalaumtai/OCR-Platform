/**
 * Sends the files of a batch to the server, a few at a time, and remembers how each one went.
 *
 * Lives outside React (a small store with `subscribe`), so the uploads carry on while the user
 * moves from the upload page to the batch dashboard. Each file is answered as soon as the server
 * has queued it (HTTP 202): uploading never waits for OCR. The server processes the queue on its
 * own, so after a page reload the dashboard still shows every document that arrived; only files
 * that had not been sent yet are lost (they exist only in this page), and the dashboard says so.
 *
 * At most MAX_CONCURRENT_UPLOADS (from /ocr/options, default 2) files are sent at the same time,
 * matching the server's own per-user limit. A file refused with "too many uploads" or a rate limit
 * is sent again after the wait the server asks for, with the same Idempotency-Key, so a retry can
 * never create or charge a second document.
 */
import { useSyncExternalStore } from 'react'
import type { ErrorDetails, ExtractionGoal, MockScenario } from '../types/ocr'
import type { BatchFile } from '../utils/batchPlan'
import { ApiError, createBatch, finishBatchUploads, uploadToBatch } from './api'

export type UploadState = 'waiting' | 'uploading' | 'accepted' | 'refused'

export interface UploadItem {
  id: string
  name: string
  size: number
  pages: number | null
  state: UploadState
  /** The server's document id, once accepted. */
  jobId?: string
  /** Why the server refused it (code + English message + details, translated by errorText). */
  error?: { code: string; message: string; details?: ErrorDetails }
}

export interface BatchUploadState {
  batchId: string
  items: UploadItem[]
  /** Every file has an answer (accepted or refused). */
  done: boolean
}

const DEFAULT_CONCURRENCY = 2
/** Waiting files are retried after "too many uploads" / rate limits, at most this often. */
const MAX_WAITS = 5

const uploads = new Map<string, BatchUploadState>()
const listeners = new Set<() => void>()

function emit() {
  for (const listener of listeners) listener()
}

function update(batchId: string, change: (state: BatchUploadState) => BatchUploadState) {
  const current = uploads.get(batchId)
  if (!current) return
  uploads.set(batchId, change(current))
  emit()
}

function setItem(batchId: string, id: string, patch: Partial<UploadItem>) {
  update(batchId, (state) => ({
    ...state,
    items: state.items.map((item) => (item.id === id ? { ...item, ...patch } : item)),
  }))
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function getUploads(batchId: string | undefined): BatchUploadState | undefined {
  return batchId ? uploads.get(batchId) : undefined
}

/** This page's uploads for a batch (undefined after a reload, or for a batch from elsewhere). */
export function useBatchUploads(batchId: string | undefined): BatchUploadState | undefined {
  return useSyncExternalStore(subscribe, () => getUploads(batchId))
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** Codes after which the same file is simply sent again later. */
const WAIT_CODES = new Set(['too_many_uploads', 'user_rate_limited', 'ip_rate_limited'])

/**
 * Creates the batch on the server, then starts sending its files in the background. Resolves with
 * the batch id as soon as the batch exists (the caller can show the dashboard straight away).
 */
export async function startBatchUpload(
  files: BatchFile[],
  {
    goal,
    mockScenario,
    concurrency = DEFAULT_CONCURRENCY,
  }: { goal: ExtractionGoal; mockScenario?: MockScenario; concurrency?: number },
): Promise<string> {
  const batch = await createBatch({
    goal,
    planned_documents: files.length,
    ...(mockScenario ? { mock_scenario: mockScenario } : {}),
  })
  const batchId = batch.batch_id
  uploads.set(batchId, {
    batchId,
    done: false,
    items: files.map((f) => ({
      id: f.id,
      name: f.file.name,
      size: f.file.size,
      pages: f.pages,
      state: 'waiting',
    })),
  })
  emit()
  void sendAll(batchId, files, Math.max(1, concurrency))
  return batchId
}

async function sendAll(batchId: string, files: BatchFile[], concurrency: number) {
  const pending = [...files]
  async function worker() {
    for (let next = pending.shift(); next; next = pending.shift()) await sendOne(batchId, next)
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, files.length) }, worker))
  update(batchId, (state) => ({ ...state, done: true }))
  // Tell the server no more files are coming (some may have been refused), so the batch can finish.
  await finishBatchUploads(batchId).catch(() => undefined)
}

async function sendOne(batchId: string, { id, file }: BatchFile) {
  for (let attempt = 0; ; attempt++) {
    setItem(batchId, id, { state: 'uploading' })
    try {
      const answer = await uploadToBatch(file, batchId, {
        idempotencyKey: `batch-${batchId}-${id}`,
      })
      setItem(batchId, id, { state: 'accepted', jobId: answer.job_id })
      return
    } catch (error) {
      const apiError =
        error instanceof ApiError ? error : new ApiError(0, 'unexpected', 'The upload failed.')
      if (WAIT_CODES.has(apiError.code) && attempt < MAX_WAITS) {
        setItem(batchId, id, { state: 'waiting' })
        await sleep((apiError.details?.retry_after_seconds ?? 2) * 1000)
        continue
      }
      setItem(batchId, id, {
        state: 'refused',
        error: { code: apiError.code, message: apiError.message, details: apiError.details },
      })
      return
    }
  }
}

/** Tests only. */
export function resetBatchUploads() {
  uploads.clear()
  emit()
}
