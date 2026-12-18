/**
 * AI document tools (Priority 1 contract §3): tasks run by the platform backend on one document,
 * in the background. Mirrors the backend's AiTask response (the task body without owner ids).
 */
import type { Language } from '../i18n/i18n'

export type AiToolName =
  'summary' | 'translation' | 'question' | 'find' | 'review' | 'fields' | 'compare'
export type AiTaskStatus = 'queued' | 'running' | 'done' | 'failed'

export interface SummaryParams {
  length: 'short' | 'detailed'
  /** The document's own language (the default), or always English / Malay (finding 3.4). */
  write_in?: 'document' | Language
}
export interface TranslationParams {
  target: Language
  source: 'auto' | Language
}
export interface QuestionParams {
  question: string
}
export interface FindParams {
  request: string
}
export interface ReviewParams {
  /** Zero-based pages to review, or null for the whole document. */
  pages: number[] | null
}
export type FieldsParams = Record<string, never>
/** Posted on the first document; `other` is the second (the user's own, finished). */
export interface CompareParams {
  other: string
}

export interface AiToolParams {
  summary: SummaryParams
  translation: TranslationParams
  question: QuestionParams
  find: FindParams
  review: ReviewParams
  fields: FieldsParams
  compare: CompareParams
}

/** POST /api/ocr/jobs/{job_id}/ai. `consent` must be literally true (checked by the server too). */
export type AiTaskRequest = {
  [T in AiToolName]: { tool: T; consent: true; language: Language; params: AiToolParams[T] }
}[AiToolName]

// ── Results (all page numbers are zero-based) ──

export interface PagedText {
  text: string
  pages: number[]
}

export interface SummaryResult {
  overview: string
  key_points: PagedText[]
  important_dates: { date: string; description: string; pages: number[] }[]
  action_items: PagedText[]
  pages_covered: number[]
  /** The language it was written in (absent on summaries made before this was recorded). */
  language?: Language
}

export interface TranslationResult {
  source_language: 'en' | 'ms' | 'other'
  target: Language
  pages: { page: number; text: string }[]
}

export interface Citation {
  page: number
  excerpt: string
  /** The excerpt was found on that page (whitespace and case aside). */
  verified: boolean
}

export interface QuestionResult {
  answer: string
  found: boolean
  citations: Citation[]
}

export interface FindItem {
  label: string
  value: string
  page: number
  excerpt: string
  verified: boolean
}

export interface FindResult {
  items: FindItem[]
  found: boolean
}

export type SuggestionStatus = 'pending' | 'accepted' | 'rejected'

export type ReviewReason =
  'spelling' | 'character' | 'broken_word' | 'spacing' | 'paragraph' | 'inconsistency'

export interface ReviewSuggestion {
  id: string
  page: number
  element: number
  original: string
  suggestion: string
  reason: ReviewReason | string
  status: SuggestionStatus
}

export interface ReviewResult {
  suggestions: ReviewSuggestion[]
}

export interface FieldSuggestion {
  id: string
  key: string
  value: string
  page: number | null
  evidence: string | null
  /** The evidence was found on that page: accepted as source "ai", else "ai_inferred". */
  verified: boolean
  status: SuggestionStatus
}

export interface FieldsResult {
  suggestions: FieldSuggestion[]
}

export interface CompareDifference {
  text: string
  /** Zero-based pages of each document. */
  first_pages: number[]
  second_pages: number[]
  importance: 'high' | 'medium' | 'low'
}

/** "Explain the differences": an overview and at most 15 differences, with pages. */
export interface CompareResult {
  overview: string
  differences: CompareDifference[]
}

export interface AiToolResults {
  summary: SummaryResult
  translation: TranslationResult
  question: QuestionResult
  find: FindResult
  review: ReviewResult
  fields: FieldsResult
  compare: CompareResult
}

interface AiTaskBase<T extends AiToolName> {
  v: number
  id: string
  job_id: string
  tool: T
  status: AiTaskStatus
  language: Language
  params: AiToolParams[T]
  created_at: string
  updated_at: string
  started_at: string | null
  finished_at: string | null
  expires_at: string | null
  /** Chunks handled so far (never a guessed percentage). */
  progress: { done: number; total: number }
  result: AiToolResults[T] | null
  error_code: string | null
  model: string | null
  /** Zero-based pages that were sent to the model. */
  pages_used: number[]
}

export type AiTask = { [T in AiToolName]: AiTaskBase<T> }[AiToolName]
export type AiTaskOf<T extends AiToolName> = AiTaskBase<T>
