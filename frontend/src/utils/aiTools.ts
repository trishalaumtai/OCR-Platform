/**
 * Pure helpers behind the AI document tools: the consent step every run goes through, which
 * pages a run sends, applying an accepted OCR-review suggestion as an ordinary correction, and
 * task progress.
 *
 * Nothing here contacts the server. The consent flow only produces a request (with
 * `consent: true`) once the user has ticked the box and pressed "Send and run".
 */
import type { Language } from '../i18n/i18n'
import type {
  AiTask,
  AiTaskRequest,
  AiToolName,
  AiToolParams,
  ReviewSuggestion,
} from '../types/aiTools'
import type { OcrResult } from '../types/ocr'
import { elementKey, isEditable } from './edits'
import { pageAt } from './resultPages'

/** A run the user has set up but not yet agreed to send: the tool and its options. */
export type AiRunDraft = { [T in AiToolName]: { tool: T; params: AiToolParams[T] } }[AiToolName]

// ── Consent ──────────────────────────────────────────────────────────────

export type ConsentFlow =
  | { phase: 'closed' }
  | {
      phase: 'asking'
      draft: AiRunDraft
      agreed: boolean
      /** "Don't ask me again in this browser", saved only when the run is sent. */
      remember: boolean
    }

export type ConsentAction =
  | { type: 'ask'; draft: AiRunDraft }
  | { type: 'agree'; agreed: boolean }
  | { type: 'remember'; remember: boolean }
  | { type: 'cancel' }
  | { type: 'sent' }

export const CONSENT_CLOSED: ConsentFlow = { phase: 'closed' }

/**
 * Each time the dialog opens, both boxes start unticked. (Once the user has chosen "Don't ask me
 * again in this browser", the dialog is not opened at all: see hooks/useConsentRun.)
 */
export function consentReducer(flow: ConsentFlow, action: ConsentAction): ConsentFlow {
  switch (action.type) {
    case 'ask':
      return { phase: 'asking', draft: action.draft, agreed: false, remember: false }
    case 'agree':
      return flow.phase === 'asking' ? { ...flow, agreed: action.agreed } : flow
    case 'remember':
      return flow.phase === 'asking' ? { ...flow, remember: action.remember } : flow
    case 'cancel':
    case 'sent':
      return CONSENT_CLOSED
  }
}

/**
 * The request to send when "Send and run" is pressed, or null when nothing may be sent (the
 * dialog is not open, or the box is not ticked).
 */
export function consentedRequest(flow: ConsentFlow, language: Language): AiTaskRequest | null {
  if (flow.phase !== 'asking' || !flow.agreed) return null
  return { ...flow.draft, consent: true, language } as AiTaskRequest
}

/** The request sent without the dialog, once the user chose not to be asked again. */
export function rememberedRequest(draft: AiRunDraft, language: Language): AiTaskRequest {
  return { ...draft, consent: true, language } as AiTaskRequest
}

/**
 * What the consent dialog says is sent: all pages, some pages, only the most relevant ones, or
 * (comparing) text from both documents with the list of differences.
 */
export type SentScope =
  | { kind: 'all'; pages: number }
  | { kind: 'pages'; pages: number[] }
  | { kind: 'relevant' }
  | { kind: 'compare' }

export function sentScope(draft: AiRunDraft, pageCount: number): SentScope {
  if (draft.tool === 'compare') return { kind: 'compare' }
  if (draft.tool === 'question' || draft.tool === 'find') return { kind: 'relevant' }
  if (draft.tool === 'review' && draft.params.pages)
    return { kind: 'pages', pages: draft.params.pages }
  return { kind: 'all', pages: pageCount }
}

// ── Tasks ────────────────────────────────────────────────────────────────

export function taskActive(task: Pick<AiTask, 'status'>): boolean {
  return task.status === 'queued' || task.status === 'running'
}

/** Steps done of total (chunks of the document), never a guessed percentage. */
export function taskProgress(task: Pick<AiTask, 'progress'>): { done: number; total: number } {
  const total = Math.max(0, task.progress?.total ?? 0)
  const done = Math.min(Math.max(0, task.progress?.done ?? 0), total)
  return { done, total }
}

/** Newest first, the order the server lists them in (kept when tasks are added locally). */
export function sortTasks(tasks: AiTask[]): AiTask[] {
  return [...tasks].sort((a, b) => b.created_at.localeCompare(a.created_at))
}

/** Error codes with their own explanation under `aiTools.errors`. */
const TASK_ERRORS = new Set([
  'assistant_timeout',
  'assistant_unreachable',
  'assistant_invalid_response',
  'assistant_model_missing',
  'interrupted',
])

export function taskErrorKey(code: string | null): string {
  return `aiTools.errors.${code && TASK_ERRORS.has(code) ? code : 'generic'}`
}

// ── OCR review suggestions ───────────────────────────────────────────────

/** The correction an accepted suggestion makes: the element's key and its new text. */
export interface SuggestionEdit {
  key: string
  text: string
}

/**
 * What accepting a review suggestion changes, worked out on the text as it is now (with the
 * user's corrections). Only the first occurrence of `original` in that element is replaced.
 * Null when it no longer applies: the element is gone or not editable, or `original` is no
 * longer in its text (the user corrected it since).
 */
export function suggestionEdit(
  reviewed: OcrResult,
  suggestion: Pick<ReviewSuggestion, 'page' | 'element' | 'original' | 'suggestion'>,
): SuggestionEdit | null {
  const page = pageAt(reviewed, suggestion.page)
  const element = page?.elements[suggestion.element]
  if (!page || !element || !isEditable(element) || !suggestion.original) return null
  const at = element.text.indexOf(suggestion.original)
  if (at < 0) return null
  const text =
    element.text.slice(0, at) +
    suggestion.suggestion +
    element.text.slice(at + suggestion.original.length)
  if (text === element.text) return null
  return { key: elementKey(page.page_number, suggestion.element), text }
}

/** Pending suggestions first, then the decided ones, each in page and reading order. */
export function orderSuggestions<T extends Pick<ReviewSuggestion, 'status' | 'page' | 'element'>>(
  suggestions: readonly T[],
): T[] {
  const rank = (s: T) => (s.status === 'pending' ? 0 : 1)
  return [...suggestions].sort(
    (a, b) => rank(a) - rank(b) || a.page - b.page || a.element - b.element,
  )
}

/** The plain text of a translation, page by page, for "Copy" and "Download (.txt)". */
export function translationText(
  pages: readonly { page: number; text: string }[],
  pageHeading: (page: number) => string,
): string {
  return pages.map((p) => `${pageHeading(p.page + 1)}\n\n${p.text.trim()}`).join('\n\n')
}
