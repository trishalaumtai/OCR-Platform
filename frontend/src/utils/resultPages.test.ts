import { describe, expect, it } from 'vitest'
import { inEnglish, inMalay } from '../test/i18n'
import type { OcrPage, OcrResult } from '../types/ocr'
import {
  describePageList,
  pageAt,
  pagesNeedingAttention,
  sortWarnings,
  totalPages,
} from './resultPages'

const page = (page_number: number, quality: OcrPage['quality'] = 'ok'): OcrPage => ({
  page_number,
  quality,
  text_layer_available: false,
  trimmed: null,
  elements: [],
})

const result = (pages: OcrPage[], page_count = pages.length, warnings: string[] = []) =>
  ({ pages, page_count, warnings }) as unknown as OcrResult

describe('page lookup', () => {
  it('finds pages by page_number, not array position (partial results)', () => {
    const r = result([page(0), page(2)], 3)
    expect(pageAt(r, 0)?.page_number).toBe(0)
    expect(pageAt(r, 1)).toBeNull()
    expect(pageAt(r, 2)?.page_number).toBe(2)
    expect(totalPages(r)).toBe(3)
  })

  it('never reports fewer pages than the result contains', () => {
    expect(totalPages(result([page(0), page(1), page(4)], 2))).toBe(5)
    expect(totalPages(result([], 0))).toBe(1)
  })
})

describe('warnings', () => {
  // Warning texts as in the mock "quality_warnings" and "empty" fixtures.
  const warnings = sortWarnings([
    'page 0: nemotron-parse failed (nemotron-parse request failed: ConnectError); used nemoretriever-ocr fallback',
    'page 1: output trimmed by degeneracy guard (R2); output cut, content after it is missing',
    'page 1: no text recognised on this page',
    'something about the whole document',
  ])

  it('files page warnings under their zero-based page, in plain language', () => {
    expect(inEnglish(warnings.byPage.get(0)![0].message)).toMatch(/backup reader/)
    expect(warnings.byPage.get(1)?.map((w) => inEnglish(w.message))).toEqual([
      'Part of this page may be missing (the reading stopped early).',
      'No text was found on this page.',
    ])
  })

  it('keeps document-level warnings separate', () => {
    expect(warnings.document).toHaveLength(1)
    expect(warnings.document[0].page).toBeNull()
  })

  it('lists pages that need attention: warnings or a non-ok quality', () => {
    const r = result([page(0), page(1), page(2, 'empty'), page(3)], 4)
    expect(pagesNeedingAttention(r, warnings)).toEqual([0, 1, 2])
  })
})

describe('describePageList', () => {
  it.each([
    [[0], 'page 1'],
    [[1, 2], 'pages 2 and 3'],
    [[0, 3, 4], 'pages 1, 4 and 5'],
  ])('%j -> %s', (indexes, text) => {
    expect(inEnglish(describePageList(indexes))).toBe(text)
  })
})

describe('page lists in Bahasa Melayu', () => {
  it('uses "halaman" and "dan"', () => {
    expect(inMalay(describePageList([1]))).toBe('halaman 2')
    expect(inMalay(describePageList([0, 3, 4]))).toBe('halaman 1, 4 dan 5')
  })
})
