import { describe, expect, it } from 'vitest'
import { el, pageOf, resultOf, SAMPLE } from '../test/fixtures'
import { buildDocumentContext } from './assistantContext'
import { applyEdits } from './edits'

describe('document text for the assistant', () => {
  it('"this page" sends only the current page', () => {
    const { text, truncated } = buildDocumentContext(SAMPLE, 'page', 1, 10_000)
    expect(text).toBe('Check stock\n\na+b')
    expect(truncated).toBe(false)
    expect(text).not.toContain('Supplies Order')
  })

  it('"whole document" labels each page', () => {
    const { text } = buildDocumentContext(SAMPLE, 'document', 0, 10_000)
    expect(text.startsWith('[Page 1]\nSupplies Order')).toBe(true)
    expect(text).toContain('[Page 2]\nCheck stock')
  })

  it('sends OCR text exactly as recognised, never translated', () => {
    const malay = resultOf([pageOf(0, [el('Text', 'Jumlah Bayaran RM 4,500')])])
    expect(buildDocumentContext(malay, 'page', 0, 10_000).text).toBe('Jumlah Bayaran RM 4,500')
  })

  it("includes the reviewer's corrections", () => {
    const reviewed = applyEdits(SAMPLE, { '1:0': 'Check stock levels' })
    expect(buildDocumentContext(reviewed, 'page', 1, 10_000).text).toContain('Check stock levels')
  })

  it('never includes the file name or other metadata', () => {
    const { text } = buildDocumentContext(SAMPLE, 'document', 0, 10_000)
    expect(text).not.toContain(SAMPLE.document_name)
    expect(text).not.toContain(SAMPLE.job_id)
    expect(text).not.toContain('nemotron')
  })

  it('cuts text at the limit and says so', () => {
    const { text, truncated } = buildDocumentContext(SAMPLE, 'document', 0, 20)
    expect(text).toHaveLength(20)
    expect(truncated).toBe(true)
  })

  it('is empty for a page with no result', () => {
    expect(buildDocumentContext(SAMPLE, 'page', 7, 10_000)).toEqual({ text: '', truncated: false })
  })
})
