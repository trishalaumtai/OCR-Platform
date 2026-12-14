import { describe, expect, it } from 'vitest'
import { batchTotals, pageProblem, planBatches, type BatchFile } from './batchPlan'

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
    })
    expect(totals.groups.map((g) => g.map((f) => f.id))).toEqual([['a.pdf', 'b.png']])
  })

  it('is not ready while pages are being counted, or with no usable file', () => {
    expect(batchTotals([item('a.pdf', 10, null, { counting: true })], limits).ready).toBe(false)
    const invalid = item('b.pdf', 10, 60, { problem: { key: 'batch.problems.tooManyPages' } })
    expect(batchTotals([invalid], limits)).toMatchObject({ ready: false, invalidFiles: 1 })
  })

  it('skips files that cannot be used instead of blocking the rest', () => {
    const invalid = item('b.pdf', 10, 60, { problem: { key: 'batch.problems.tooManyPages' } })
    const totals = batchTotals([item('a.pdf', 10, 1), invalid, item('c.pdf', 10, 1)], limits)
    expect(totals).toMatchObject({ ready: true, invalidFiles: 1 })
    expect(totals.groups.map((g) => g.map((f) => f.id))).toEqual([['a.pdf', 'c.pdf']])
  })

  it('splits a selection over the batch limits into batches that each fit', () => {
    const ids = (files: BatchFile[]) => planBatches(files, limits).map((g) => g.map((f) => f.id))
    // At most 3 files per batch.
    expect(ids(['a', 'b', 'c', 'd', 'e'].map((n) => item(n, 1, 1)))).toEqual([
      ['a', 'b', 'c'],
      ['d', 'e'],
    ])
    // At most 1 MB per batch.
    expect(ids([item('a', 600_000, 1), item('b', 600_000, 1), item('c', 10, 1)])).toEqual([
      ['a'],
      ['b', 'c'],
    ])
    // At most 100 pages per batch; an unknown count is taken as the per-document maximum (50).
    expect(ids([item('a', 1, 40), item('b', 1, 40), item('c', 1, 30), item('d', 1, null)])).toEqual(
      [
        ['a', 'b'],
        ['c', 'd'],
      ],
    )
    expect(ids([item('a', 1, null), item('b', 1, null), item('c', 1, null)])).toEqual([
      ['a', 'b'],
      ['c'],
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
    expect(planBatches(many, {}).map((g) => g.length)).toEqual([10, 1])
  })
})
