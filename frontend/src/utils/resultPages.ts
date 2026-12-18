/**
 * Page-level views of an OCR result for the review workspace: which page is which, which
 * warnings belong to which page, and which pages need a second look.
 *
 * Pages are looked up by their `page_number`, never by array position, so a partial result
 * (pages missing from `pages`) still lines up with the original document.
 */
import type { Message } from '../i18n/i18n'
import type { OcrPage, OcrResult } from '../types/ocr'
import { pageQuality } from './pageChecks'
import { describeWarning, type PlainWarning } from './plainLanguage'

/** How many pages the review workspace can step through (the larger of the two counts). */
export function totalPages(result: OcrResult): number {
  const highest = result.pages.reduce((max, page) => Math.max(max, page.page_number + 1), 0)
  return Math.max(result.page_count, highest, 1)
}

/** The result page for a zero-based page index, or null if the result has nothing for it. */
export function pageAt(result: OcrResult, pageIndex: number): OcrPage | null {
  return result.pages.find((page) => page.page_number === pageIndex) ?? null
}

export interface SortedWarnings {
  /** Warnings that are about the whole document. */
  document: PlainWarning[]
  /** Warnings per zero-based page index. */
  byPage: Map<number, PlainWarning[]>
}

/** Translates the service's warnings into plain language and files them under their page. */
export function sortWarnings(warnings: string[]): SortedWarnings {
  const sorted: SortedWarnings = { document: [], byPage: new Map() }
  for (const warning of warnings) {
    const plain = describeWarning(warning)
    if (plain.page === null) {
      sorted.document.push(plain)
    } else {
      const index = plain.page - 1 // describeWarning numbers pages from 1 for people
      sorted.byPage.set(index, [...(sorted.byPage.get(index) ?? []), plain])
    }
  }
  return sorted
}

/**
 * Zero-based indexes of pages that need a second look (pageChecks.ts) or have warnings, in page
 * order. Pass the reviewed result, so a corrected figure no longer counts.
 */
export function pagesNeedingAttention(result: OcrResult, warnings: SortedWarnings): number[] {
  const indexes = new Set<number>(warnings.byPage.keys())
  for (const page of result.pages) {
    if (pageQuality(page) !== 'ok') indexes.add(page.page_number)
  }
  return [...indexes].sort((a, b) => a - b)
}

/** "page 2", "pages 2 and 3", "pages 1, 4 and 5" (1-based, for people; translated by the caller). */
export function describePageList(indexes: number[]): Message {
  const numbers = indexes.map((i) => String(i + 1))
  if (numbers.length === 1) return { key: 'review.pageList.one', values: { page: numbers[0] } }
  return {
    key: 'review.pageList.many',
    values: { list: numbers.slice(0, -1).join(', '), last: numbers.at(-1)! },
  }
}
