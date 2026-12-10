import { describe, expect, it } from 'vitest'
import { batchTotals, pageProblem, type BatchFile } from './batchPlan'

const limits = {
  max_pages_per_document: 50,
  max_files_per_batch: 3,
  max_batch_size_mb: 1,
  max_batch_pages: 100,
}

function item(
  name: string,
  size: number,
  pages: number | null,
  extra: Partial<BatchFile> = {},
): BatchFile {
  return {
    id: name,
    file: new File([new Uint8Array(size)], name),
    pages,
    counting: false,
    problem: null,
    ...extra,
  }
}

describe('batch plan', () => {
  it('adds up files, size and pages, and is ready when everything is valid', () => {
    const totals = batchTotals([item('a.pdf', 1000, 10), item('b.png', 2000, 1)], limits)
    expect(totals).toMatchObject({
      files: 2,
      sizeBytes: 3000,
      pages: 11,
      ready: true,
      problems: [],
    })
  })

  it('is not ready while pages are being counted, or with an invalid file', () => {
    expect(batchTotals([item('a.pdf', 10, null, { counting: true })], limits).ready).toBe(false)
    const invalid = item('b.pdf', 10, 60, { problem: { key: 'batch.problems.tooManyPages' } })
    expect(batchTotals([invalid], limits)).toMatchObject({ ready: false, invalidFiles: 1 })
  })

  it('names every batch limit that is exceeded', () => {
    const files = [
      item('a.pdf', 600_000, 40),
      item('b.pdf', 600_000, 40),
      item('c.pdf', 10, 30),
      item('d.pdf', 10, 1),
    ]
    const keys = batchTotals(files, limits).problems.map((p) => p.key)
    expect(keys).toEqual([
      'batch.problems.tooManyFiles',
      'batch.problems.tooLarge',
      'batch.problems.tooManyPagesTotal',
    ])
  })

  it('lets the server decide when a page count could not be read', () => {
    const totals = batchTotals([item('a.pdf', 10, null)], limits)
    expect(totals).toMatchObject({ ready: true, pagesUncertain: true, pages: 0 })
  })

  it('refuses a document over the per-document page limit', () => {
    expect(pageProblem(51, limits)).toEqual({
      key: 'batch.problems.tooManyPages',
      values: { pages: 51, max: 50 },
    })
    expect(pageProblem(50, limits)).toBeNull()
    expect(pageProblem(null, limits)).toBeNull()
  })

  it('uses the documented defaults with an older backend', () => {
    const many = Array.from({ length: 11 }, (_, n) => item(`${n}.png`, 1, 1))
    expect(batchTotals(many, {}).problems.map((p) => p.key)).toEqual([
      'batch.problems.tooManyFiles',
    ])
  })
})
