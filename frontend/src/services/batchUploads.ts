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
 * never create or charge a second document. When the user's queue is full, the file waits (much
 * longer) until earlier documents have finished.
 */
import { useSyncExternalStore } from 'react'
import type { ErrorDetails, ExtractionGoal, FieldRequest, PictureOptions } from '../types/ocr'
import type { BatchFile } from '../utils/batchPlan'
import { isPasswordError } from '../utils/pdfPassword'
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
  /** Password retries so far (each uses its own Idempotency-Key). */
  passwordAttempts?: number
  /** The user chose not to unlock this PDF. */
  passwordSkipped?: boolean
}

export interface BatchUploadState {
  batchId: string
  items: UploadItem[]
  /** Every file has an answer (accepted or refused). */
  done: boolean
  /**
   * Some PDFs were refused for a missing or wrong password: the server is told the uploads are
   * finished only once each has been unlocked or skipped.
   */
  awaitingPasswords?: boolean
}

const DEFAULT_CONCURRENCY = 2
/** Waiting files are retried after "too many uploads" / rate limits, at most this often. */
const MAX_WAITS = 5
/**
 * "Your queue is full" (too many of the user's documents waiting): a large selection is sent as
 * the earlier documents finish, so the file waits much longer before it is given up (about two
 * hours at the server's 30-second hint).
 */
const MAX_QUEUE_WAITS = 240

const uploads = new Map<string, BatchUploadState>()
/**
 * The files refused for their password, kept (in memory only) so they can be sent again with one.
 * Keyed "batchId:itemId"; dropped once accepted or skipped.
 */
const lockedFiles = new Map<string, File>()
const lockedKey = (batchId: string, id: string) => `${batchId}:${id}`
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

interface BatchOptions {
  goal: ExtractionGoal
  part_number?: number
  part_count?: number
  fields?: FieldRequest
  pictures?: PictureOptions
  concurrency?: number
}

/**
 * Creates the batch on the server, then starts sending its files in the background. Resolves with
 * the batch id as soon as the batch exists (the caller can show the dashboard straight away).
 */
export async function startBatchUpload(files: BatchFile[], options: BatchOptions): Promise<string> {
  return (await createAndSend(files, options)).batchId
}

/**
 * Sends a selection split into several batches (see planBatches), one batch after another: the
 * next batch is created once every file of the one before has an answer. Resolves with the first
 * batch's id as soon as it exists; the others follow in the background.
 */
export async function startSplitUpload(
  groups: BatchFile[][],
  options: BatchOptions,
): Promise<string> {
  const [first, ...rest] = groups
  // Several batches are numbered ("Batch 1 of 3"); a selection that fits in one is not.
  const part = (index: number) =>
    groups.length > 1 ? { part_number: index + 1, part_count: groups.length } : {}
  const started = await createAndSend(first, { ...options, ...part(0) })
  void (async () => {
    let previous = started.sent
    for (const [index, group] of rest.entries()) {
      await previous
      const next = await createWhenAllowed(group, { ...options, ...part(index + 1) })
      if (!next) return
      previous = next.sent
    }
  })()
  return started.batchId
}

/** Creates a later batch, waiting while the server asks to (rate limits); null if it refuses. */
async function createWhenAllowed(files: BatchFile[], options: BatchOptions) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await createAndSend(files, options)
    } catch (error) {
      const code = error instanceof ApiError ? error.code : ''
      if (!WAIT_CODES.has(code) || attempt >= MAX_WAITS) return null
      await sleep(((error as ApiError).details?.retry_after_seconds ?? 2) * 1000)
    }
  }
}

async function createAndSend(
  files: BatchFile[],
  {
    goal,
    fields,
    pictures,
    part_number,
    part_count,
    concurrency = DEFAULT_CONCURRENCY,
  }: BatchOptions,
): Promise<{ batchId: string; sent: Promise<void> }> {
  const batch = await createBatch({
    goal,
    planned_documents: files.length,
    ...(part_number && part_count ? { part_number, part_count } : {}),
    ...(fields ? { fields } : {}),
    ...(pictures ? { pictures } : {}),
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
  const sent = sendAll(batchId, files, Math.max(1, concurrency))
  return { batchId, sent }
}

async function sendAll(batchId: string, files: BatchFile[], concurrency: number) {
  const pending = [...files]
  async function worker() {
    for (let next = pending.shift(); next; next = pending.shift()) await sendOne(batchId, next)
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, files.length) }, worker))
  update(batchId, (state) => ({ ...state, done: true }))
  await finishUnlessAwaitingPasswords(batchId)
}

const awaitingPassword = (item: UploadItem) =>
  item.state === 'refused' && isPasswordError(item.error?.code) && !item.passwordSkipped

/**
 * Tells the server no more files are coming (some may have been refused), so the batch can
 * finish; unless a PDF is still waiting for its password.
 */
async function finishUnlessAwaitingPasswords(batchId: string) {
  const state = uploads.get(batchId)
  if (!state || !state.done) return
  const waiting = state.items.some(awaitingPassword)
  update(batchId, (s) => ({ ...s, awaitingPasswords: waiting }))
  if (!waiting) await finishBatchUploads(batchId).catch(() => undefined)
}

/** Sends a PDF refused for its password again, with the password the user typed (used once). */
export async function retryWithPassword(batchId: string, id: string, password: string) {
  const file = lockedFiles.get(lockedKey(batchId, id))
  const item = uploads.get(batchId)?.items.find((i) => i.id === id)
  if (!file || !item || !awaitingPassword(item)) return
  const attempt = (item.passwordAttempts ?? 0) + 1
  setItem(batchId, id, { state: 'uploading', error: undefined, passwordAttempts: attempt })
  try {
    const answer = await uploadToBatch(file, batchId, {
      // A new key: the refused attempt created no document, and this one carries a password.
      idempotencyKey: `batch-${batchId}-${id}-password-${attempt}`,
      pdfPassword: password,
    })
    lockedFiles.delete(lockedKey(batchId, id))
    setItem(batchId, id, { state: 'accepted', jobId: answer.job_id })
  } catch (error) {
    const apiError =
      error instanceof ApiError ? error : new ApiError(0, 'unexpected', 'The upload failed.')
    if (!isPasswordError(apiError.code)) lockedFiles.delete(lockedKey(batchId, id))
    setItem(batchId, id, {
      state: 'refused',
      error: { code: apiError.code, message: apiError.message, details: apiError.details },
    })
  }
  await finishUnlessAwaitingPasswords(batchId)
}

/** Gives up on the PDFs still waiting for a password, so the batch can finish without them. */
export async function skipLockedFiles(batchId: string) {
  const state = uploads.get(batchId)
  if (!state) return
  for (const item of state.items) lockedFiles.delete(lockedKey(batchId, item.id))
  update(batchId, (s) => ({
    ...s,
    awaitingPasswords: false,
    items: s.items.map((item) =>
      awaitingPassword(item) ? { ...item, passwordSkipped: true } : item,
    ),
  }))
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
      const mayWait =
        (WAIT_CODES.has(apiError.code) && attempt < MAX_WAITS) ||
        (apiError.code === 'queue_full' && attempt < MAX_QUEUE_WAITS)
      if (mayWait) {
        setItem(batchId, id, { state: 'waiting' })
        const fallback = apiError.code === 'queue_full' ? 30 : 2
        await sleep((apiError.details?.retry_after_seconds ?? fallback) * 1000)
        continue
      }
      // A PDF that needs a password: keep the file (memory only) so it can be sent with one.
      if (isPasswordError(apiError.code)) lockedFiles.set(lockedKey(batchId, id), file)
      setItem(batchId, id, {
        state: 'refused',
        error: { code: apiError.code, message: apiError.message, details: apiError.details },
      })
      return
    }
  }
}

/** True when this refused file can be sent again with a password. */
export function canRetryWithPassword(batchId: string, item: UploadItem): boolean {
  return awaitingPassword(item) && lockedFiles.has(lockedKey(batchId, item.id))
}

/** Tests only. */
export function resetBatchUploads() {
  uploads.clear()
  lockedFiles.clear()
  emit()
}
