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
  invalidFiles: number
  /** Batch-wide problems: too many files, too large, too many pages. */
  problems: Message[]
  /** Ready to send: at least one file, every file valid, every count read, within every limit. */
  ready: boolean
}

export function batchTotals(files: BatchFile[], capabilities: BatchLimits): BatchTotals {
  const { maxFiles, maxMb, maxBatchPages } = limitsOf(capabilities)
  const sizeBytes = files.reduce((sum, f) => sum + f.file.size, 0)
  const pages = files.reduce((sum, f) => sum + (f.pages ?? 0), 0)
  const counting = files.some((f) => f.counting)
  const invalidFiles = files.filter((f) => f.problem).length
  const problems: Message[] = []
  if (files.length > maxFiles) {
    problems.push({
      key: 'batch.problems.tooManyFiles',
      values: { count: files.length, max: maxFiles },
    })
  }
  if (sizeBytes > maxMb * 1024 * 1024) {
    problems.push({ key: 'batch.problems.tooLarge', values: { max: maxMb } })
  }
  if (pages > maxBatchPages) {
    problems.push({
      key: 'batch.problems.tooManyPagesTotal',
      values: { pages, max: maxBatchPages },
    })
  }
  return {
    files: files.length,
    sizeBytes,
    pages,
    pagesUncertain: files.some((f) => f.pages === null && !f.problem),
    counting,
    invalidFiles,
    problems,
    ready: files.length > 0 && !counting && invalidFiles === 0 && problems.length === 0,
  }
}
