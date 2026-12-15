import { describe, expect, it } from 'vitest'
import type { ProcessDocumentResponse } from '../types/ocr'
import { stripInlineMarkup, withPlainText } from './inlineMarkup'
import { parseLatexTable } from './latexTable'

// The strings are the live model's output for a synthetic invoice (same cases as the backend's
// tests/test_inline_markup.py).
describe('stripInlineMarkup', () => {
  it.each([
    ['**TAX INVOICE**', 'TAX INVOICE'],
    ['_**Total:**_**RM 45.00**_', 'Total:RM 45.00'],
    ['**a** and **b**', 'a and b'],
    ['***both***', 'both'],
    ['*italic* text', 'italic text'],
    ['an _emphasised_ word', 'an emphasised word'],
    ['x<sup>2</sup> and H<sub>2</sub>O', 'x2 and H2O'],
    ['Invoice No:INV-TEST-0042', 'Invoice No:INV-TEST-0042'],
    ['file_name_here', 'file_name_here'],
    ['Name: ______', 'Name: ______'],
    ['2*3*4 = 24', '2*3*4 = 24'],
    ['a \\_b\\_ c', 'a \\_b\\_ c'],
    ['* ', '* '],
    ['______', '______'],
    // Bold around nothing: the OCR's blank cell beside a bold section heading reads as empty.
    ['**', ''],
    ['**** ', ''],
    ['** **', ''],
  ])('%s', (raw, plain) => {
    expect(stripInlineMarkup(raw)).toBe(plain)
  })

  it('leaves the blank bold cells of a section heading row empty', () => {
    const latex =
      '\\begin{tabular}{lrr}\n**Financial Ratios (\\%)** & ** & ** \\\\\nTier 1 ratio & **15.8** & 15.9 \\\\\n\\end{tabular}'
    expect(parseLatexTable(latex)).toEqual([
      ['Financial Ratios (%)', '', ''],
      ['Tier 1 ratio', '15.8', '15.9'],
    ])
  })

  it('reads bold table headers', () => {
    const latex =
      '\\begin{tabular}{cc}\n**Description** & **Qty**\\\\\nA4 Notebook & 10\\\\\n\\end{tabular}'
    expect(parseLatexTable(latex)).toEqual([
      ['Description', 'Qty'],
      ['A4 Notebook', '10'],
    ])
  })
})

describe('withPlainText', () => {
  it('cleans text elements and leaves formulas and tables as they are', () => {
    const element = (type: string, text: string) => ({ type, text }) as never
    const response = {
      result: {
        pages: [
          {
            elements: [
              element('Title', '**TAX INVOICE**'),
              element('Formula', '\\( a_1 * b_2 \\)'),
              element('Table', '\\begin{tabular}{l}\n**Qty** \\\\\n\\end{tabular}'),
            ],
          },
        ],
      },
    } as unknown as ProcessDocumentResponse
    const texts = withPlainText(response).result.pages[0].elements.map((e) => e.text)
    expect(texts).toEqual([
      'TAX INVOICE',
      '\\( a_1 * b_2 \\)',
      '\\begin{tabular}{l}\n**Qty** \\\\\n\\end{tabular}',
    ])
  })
})
