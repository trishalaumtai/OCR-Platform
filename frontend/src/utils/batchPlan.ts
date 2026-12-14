/**
 * The batch being put together on the upload page: per-file checks and the batch totals against
 * the server's limits (GET /api/ocr/options). Pure functions, so the rules are unit-tested; the
 * server applies the same limits again when the files arrive.
 */
import type { Message } from '../i18n/i18n'
import type { OcrCapabilities } from '../types/ocr'

export interface BatchFile {
  /** Stable while the file is in the list (also the upload's Idempotency-Key). */
  id: string
  file: File
  /** null while counting, or when the count could not be read (the server decides). */
  pages: number | null
  counting: boolean
  /** Why this file cannot be sent, or null. */
  problem: Message | null
}

export type BatchLimits = Pick<
  OcrCapabilities,
  'max_pages_per_document' | 'max_files_per_batch' | 'max_batch_size_mb' | 'max_batch_pages'
>

/** Defaults for an older backend that does not publish its limits (the server still enforces its own). */
export const DEFAULT_LIMITS = {
  max_pages_per_document: 50,
  max_files_per_batch: 10,
  max_batch_size_mb: 500,
  max_batch_pages: 500,
}

export function limitsOf(capabilities: BatchLimits) {
  return {
    maxPages: capabilities.max_pages_per_document ?? DEFAULT_LIMITS.max_pages_per_document,
    maxFiles: capabilities.max_files_per_batch ?? DEFAULT_LIMITS.max_files_per_batch,
    maxMb: capabilities.max_batch_size_mb ?? DEFAULT_LIMITS.max_batch_size_mb,
    maxBatchPages: capabilities.max_batch_pages ?? DEFAULT_LIMITS.max_batch_pages,
  }
}

/** The per-file page-limit check, once the pages are known. */
export function pageProblem(pages: number | null, capabilities: BatchLimits): Message | null {
  const { maxPages } = limitsOf(capabilities)
  return pages !== null && pages > maxPages
    ? { key: 'batch.problems.tooManyPages', values: { pages, max: maxPages } }
    : null
}

export interface BatchTotals {
  files: number
  sizeBytes: number
  /** Pages of the files whose count is known. */
  pages: number
  /** Some counts are still being read (or could not be read). */
  pagesUncertain: boolean
  counting: boolean
  /** Files that cannot be used: they are skipped when the batch is sent. */
  invalidFiles: number
  /** The usable files, grouped into batches that each fit the server's limits. */
  groups: BatchFile[][]
  /** Ready to send: every count read and at least one usable file. */
  ready: boolean
}

/**
 * Splits the usable files (no problem), in order, into batches that each stay within the batch
 * limits: at most maxFiles documents, maxMb megabytes and maxBatchPages pages. A file whose page
 * count is unknown is counted at the per-document maximum, so the server never refuses a group.
 * The server's limits are not raised: a large selection simply becomes several batches.
 */
export function planBatches(files: BatchFile[], capabilities: BatchLimits): BatchFile[][] {
  const { maxFiles, maxMb, maxBatchPages, maxPages } = limitsOf(capabilities)
  const maxBytes = maxMb * 1024 * 1024
  const groups: BatchFile[][] = []
  let current: BatchFile[] = []
  let bytes = 0
  let pages = 0
  for (const f of files) {
    if (f.problem) continue
    const filePages = f.pages ?? maxPages
    const fits =
      current.length < maxFiles &&
      bytes + f.file.size <= maxBytes &&
      pages + filePages <= maxBatchPages
    if (!fits && current.length > 0) {
      groups.push(current)
      current = []
      bytes = 0
      pages = 0
    }
    current.push(f)
    bytes += f.file.size
    pages += filePages
  }
  if (current.length > 0) groups.push(current)
  return groups
}

export function batchTotals(files: BatchFile[], capabilities: BatchLimits): BatchTotals {
  const sizeBytes = files.reduce((sum, f) => sum + f.file.size, 0)
  const pages = files.reduce((sum, f) => sum + (f.pages ?? 0), 0)
  const counting = files.some((f) => f.counting)
  const invalidFiles = files.filter((f) => f.problem).length
  const groups = planBatches(files, capabilities)
  return {
    files: files.length,
    sizeBytes,
    pages,
    pagesUncertain: files.some((f) => f.pages === null && !f.problem),
    counting,
    invalidFiles,
    groups,
    ready: !counting && groups.length > 0,
  }
}
