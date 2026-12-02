/**
 * Manual corrections to an OCR result.
 *
 * Edits are stored apart from the result, as "page:element → corrected text", so the original OCR
 * output is never changed: `applyEdits` builds a separate "reviewed" copy for display and export,
 * and the original stays available for "Show original" and the JSON export's audit trail.
 */
import type { ElementType, OcrElement, OcrResult } from '../types/ocr'

/** Corrected text per element, keyed by `elementKey`. */
export type ElementEdits = Readonly<Record<string, string>>

/** Element types whose text a reviewer can correct. Pictures have no text of their own to fix. */
export const EDITABLE_TYPES: ReadonlySet<ElementType> = new Set([
  'Title',
  'Section-header',
  'Text',
  'Caption',
  'Formula',
  'Table',
])

export function isEditable(element: OcrElement): boolean {
  return EDITABLE_TYPES.has(element.type)
}

/** Stable key for an element: its page's `page_number` (zero-based) and its position on the page. */
export function elementKey(pageNumber: number, elementIndex: number): string {
  return `${pageNumber}:${elementIndex}`
}

/** The original element for a key, or null if the result has no such element. */
export function elementAtKey(result: OcrResult, key: string): OcrElement | null {
  const [pageNumber, index] = key.split(':').map(Number)
  const page = result.pages.find((p) => p.page_number === pageNumber)
  return page?.elements[index] ?? null
}

/**
 * The result with every correction applied. Returns the same object when there are no edits, and
 * never mutates the original (only the pages and elements that changed are copied).
 */
export function applyEdits(result: OcrResult, edits: ElementEdits): OcrResult {
  if (Object.keys(edits).length === 0) return result
  return {
    ...result,
    pages: result.pages.map((page) => {
      const changed = page.elements.some((_, i) => elementKey(page.page_number, i) in edits)
      if (!changed) return page
      return {
        ...page,
        elements: page.elements.map((element, i) => {
          const key = elementKey(page.page_number, i)
          return key in edits ? { ...element, text: edits[key] } : element
        }),
      }
    }),
  }
}

export interface EditRecord {
  /** One-based, for people. */
  page: number
  element_index: number
  type: ElementType
  original: string
  edited: string
}

/** Every correction with its original text, in page and reading order (for the JSON export). */
export function listEdits(result: OcrResult, edits: ElementEdits): EditRecord[] {
  return Object.entries(edits)
    .map(([key, edited]) => ({ key, element: elementAtKey(result, key), edited }))
    .filter((entry): entry is { key: string; element: OcrElement; edited: string } =>
      Boolean(entry.element),
    )
    .map(({ key, element, edited }) => {
      const [pageNumber, index] = key.split(':').map(Number)
      return {
        page: pageNumber + 1,
        element_index: index,
        type: element.type,
        original: element.text,
        edited,
      }
    })
    .sort((a, b) => a.page - b.page || a.element_index - b.element_index)
}
