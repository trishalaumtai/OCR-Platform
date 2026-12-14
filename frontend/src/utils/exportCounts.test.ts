import { describe, expect, it } from 'vitest'
import type { OcrElement, OcrResult } from '../types/ocr'
import { countHint, exportCounts } from './exportCounts'

const el = (type: OcrElement['type'], text = '', extra: Partial<OcrElement> = {}) =>
  ({ type, text, bbox: null, description: '', image_url: null, ...extra }) as OcrElement

const result = (elements: OcrElement[]) =>
  ({ pages: [{ page_number: 0, elements }] }) as unknown as OcrResult

describe('export counts', () => {
  it('counts tables, grid tables, pictures with an image and formulas', () => {
    const counts = exportCounts(
      result([
        el('Table', String.raw`\begin{tabular}{ll} a & b \\ \end{tabular}`),
        el('Table', 'not a grid'),
        el('Picture', '', { image_url: '/media/x/picture_0.png' }),
        el('Picture'), // no image: not in the pictures ZIP
        el('Formula', String.raw`\(x\)`),
        el('Text', 'hello'),
      ]),
    )
    expect(counts).toEqual({ tables: 2, gridTables: 1, pictures: 1, formulas: 1 })
  })

  it('gives a count line only when there is something to count', () => {
    const counts = { tables: 5, gridTables: 4, pictures: 0, formulas: 0 }
    expect(countHint('xlsx', counts)).toEqual(['export.counts.xlsx', { count: 5 }])
    expect(countHint('csv', counts)).toEqual(['export.counts.csv', { count: 4 }])
    expect(countHint('images', counts)).toBeNull()
    expect(countHint('docx', counts)).toBeNull()
  })
})
