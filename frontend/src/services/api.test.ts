import { describe, expect, it } from 'vitest'
import { isProcessDocumentResponse } from './api'

const valid = {
  source: 'mock',
  simulated: true,
  uploaded_file: { filename: 'a.pdf' },
  result: { page_count: 1, pages: [{ elements: [] }], warnings: [] },
}

describe('isProcessDocumentResponse', () => {
  it('accepts a well-formed response', () => {
    expect(isProcessDocumentResponse(valid)).toBe(true)
  })

  it.each([
    ['null', null],
    ['an HTML error page', '<html>'],
    ['an unknown source', { ...valid, source: 'cache' }],
    ['no result', { ...valid, result: null }],
    ['pages that are not a list', { ...valid, result: { ...valid.result, pages: {} } }],
    ['a page without elements', { ...valid, result: { ...valid.result, pages: [{}] } }],
  ])('rejects %s', (_, body) => {
    expect(isProcessDocumentResponse(body)).toBe(false)
  })
})
