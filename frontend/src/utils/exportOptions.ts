/**
 * Pure helpers behind the export UI: which formats can be chosen (and why not), which one to
 * recommend, the order of the goal cards, and the progress text of a multi-document ZIP. Every
 * file is made on the server; nothing here builds one.
 */
import type { TFunction } from 'i18next'
import { errorText } from '../i18n/i18n'
import { ApiError } from '../services/api'
import type {
  BatchExportFormat,
  ExportAvailability,
  ExportFormat,
  ExportJob,
  ExtractionGoal,
  GoalInfo,
  StoredDocument,
} from '../types/ocr'
import { EXPORT_FORMATS, MORE_EXPORT_FORMATS } from '../types/ocr'

/** Reason codes with their own explanation in the dictionaries (`export.reasons.*`). */
const KNOWN_REASONS = new Set([
  'no_tables',
  'no_text',
  'no_positions',
  'original_missing',
  'unsupported_source',
  'table_not_found',
  'no_images',
  'processing',
])

/** Translation key explaining why a format cannot be exported. */
export function reasonKey(reason: string | null | undefined): string {
  return `export.reasons.${reason && KNOWN_REASONS.has(reason) ? reason : 'unknown'}`
}

export interface ExportOption {
  format: ExportFormat
  /** null when the format can be downloaded; else the translation key of the reason. */
  unavailable: string | null
  recommended: boolean
  /** Shown under "More formats" (LaTeX, knowledge base, pictures) rather than in the main list. */
  more: boolean
}

/**
 * The Export menu: every format in menu order (the eight main ones, then "More formats"), each with its availability (from the
 * server's `exports` list) and the goal's recommendation (the first of its formats that is
 * available). Without an `exports` list (an older backend) every format is offered and the server
 * explains a refusal. While the document is still processing nothing can be exported.
 */
export function exportOptions(
  exports: ExportAvailability[] | undefined,
  goalFormats: readonly ExportFormat[],
  { processing = false }: { processing?: boolean } = {},
): ExportOption[] {
  const byFormat = new Map((exports ?? []).map((entry) => [entry.format, entry]))
  const unavailable = (format: ExportFormat): string | null => {
    if (processing) return reasonKey('processing')
    const entry = byFormat.get(format)
    if (!exports || !entry) return null
    return entry.available ? null : reasonKey(entry.reason)
  }
  const options = EXPORT_FORMATS.map((format) => ({
    format,
    unavailable: unavailable(format),
    recommended: false,
    more: MORE_EXPORT_FORMATS.includes(format),
  }))
  const best = goalFormats.find((format) =>
    options.some((o) => o.format === format && o.unavailable === null),
  )
  return options.map((o) => ({ ...o, recommended: o.format === best }))
}

/**
 * A failed export in the current language. "Cannot make this format" names the reason, "not
 * finished yet" says so; anything else uses the usual error text (rate limits, sign-in, network).
 */
export function exportErrorText(t: TFunction, language: string, error: unknown): string {
  if (!(error instanceof ApiError)) return t('export.failed')
  if (error.code === 'export_unavailable' && error.details?.reason)
    return t(reasonKey(error.details.reason))
  if (error.code === 'job_not_done') return t(reasonKey('processing'))
  return errorText(t, language, error)
}

// ── Goals ─────────────────────────────────────────────────────────────────

/** The order of the goal cards on the upload page. */
export const GOAL_ORDER: readonly ExtractionGoal[] = [
  'editable_copy',
  'text_only',
  'searchable_pdf',
  'tables',
  'key_information',
  'accessible',
]

/** Goals in card order; goals this frontend does not know yet follow, in the server's order. */
export function orderGoals(goals: readonly GoalInfo[]): GoalInfo[] {
  const rank = (goal: GoalInfo) => {
    const index = GOAL_ORDER.indexOf(goal.id)
    return index === -1 ? GOAL_ORDER.length : index
  }
  return goals
    .map((goal, index) => ({ goal, index }))
    .sort((a, b) => rank(a.goal) - rank(b.goal) || a.index - b.index)
    .map(({ goal }) => goal)
}

/** Whether a goal can be chosen (an older backend does not send `available`). */
export function goalAvailable(goal: Pick<GoalInfo, 'available'>): boolean {
  return goal.available !== false
}

/** A format's short name, e.g. "Word" or "Excel". */
export function formatName(t: TFunction, format: BatchExportFormat): string {
  return t(`export.short.${format}`)
}

/** "Word · Markdown · HTML · JSON": the goal's suggested formats in the current language. */
export function suggestedFormats(t: TFunction, formats: readonly ExportFormat[]): string {
  return formats.map((format) => formatName(t, format)).join(' · ')
}

// ── Multi-document ZIPs ──────────────────────────────────────────────────

/** The formats offered for a ZIP of several documents, in picker order. */
export const BATCH_EXPORT_FORMATS: readonly BatchExportFormat[] = [
  'docx',
  'pdf',
  'xlsx',
  'txt',
  'md',
  'json',
  'html',
  'csv',
  'tex',
  'jsonl',
  'images',
]

/** Documents handled so far (exported, failed or skipped) of the export's total. */
export function exportProgress(job: ExportJob): { handled: number; total: number } {
  const total = Math.max(0, job.total)
  const handled = Math.min(total, job.completed + job.failed + job.skipped)
  return { handled, total }
}

export function exportActive(job: ExportJob): boolean {
  return job.status === 'queued' || job.status === 'running'
}

/**
 * One line about an export: "Waiting to start", "3 of 10 documents", or when it is done or
 * failed, the counts. Failed and skipped documents are added when there are any.
 */
export function exportProgressText(t: TFunction, job: ExportJob): string {
  const { handled, total } = exportProgress(job)
  const parts = [
    job.status === 'queued' && handled === 0
      ? t('zipExport.progress.queued')
      : t('zipExport.progress.documents', { handled, count: total }),
  ]
  if (job.failed > 0) parts.push(t('zipExport.progress.failed', { count: job.failed }))
  if (job.skipped > 0) parts.push(t('zipExport.progress.skipped', { count: job.skipped }))
  return parts.join(' · ')
}

/** Only finished documents can go into a ZIP. */
export function selectableForExport(document: Pick<StoredDocument, 'status'>): boolean {
  return document.status === 'done'
}

/** The ids of every completed document ("Select all completed"). */
export function completedIds(documents: readonly StoredDocument[]): string[] {
  return documents.filter(selectableForExport).map((d) => d.job_id)
}

/** Drops ids of documents that are gone or no longer selectable (deleted, expired, retried). */
export function pruneSelection(
  selected: ReadonlySet<string>,
  documents: readonly StoredDocument[],
): Set<string> {
  const allowed = new Set(completedIds(documents))
  return new Set([...selected].filter((id) => allowed.has(id)))
}
