/**
 * The document text the AI assistant may see, built only when the user has opted in.
 *
 * Uses the reviewed result (the user's corrections included), exactly as text: nothing is
 * translated or rewritten. Only the scope the user chose is included ("this page" by default, or
 * the whole document), never the original file, file names or other metadata. Text longer than
 * the backend's limit is cut at the end (the backend applies the same limit again).
 */
import type { OcrResult } from '../types/ocr'
import { pageAt } from './resultPages'
import { documentToPlainText, pageToPlainText } from './resultText'

export type ContextScope = 'page' | 'document'

export interface DocumentContext {
  text: string
  truncated: boolean
}

export function buildDocumentContext(
  result: OcrResult,
  scope: ContextScope,
  pageIndex: number,
  maxChars: number,
): DocumentContext {
  let text: string
  if (scope === 'page') {
    const page = pageAt(result, pageIndex)
    text = page ? pageToPlainText(page) : ''
  } else {
    // Pages are labelled so the assistant can say where it found something.
    text = result.pages
      .map((page) => {
        const body = pageToPlainText(page)
        return body ? `[Page ${page.page_number + 1}]\n${body}` : ''
      })
      .filter(Boolean)
      .join('\n\n')
    if (!text) text = documentToPlainText(result)
  }
  text = text.trim()
  if (text.length <= maxChars) return { text, truncated: false }
  return { text: text.slice(0, maxChars), truncated: true }
}
