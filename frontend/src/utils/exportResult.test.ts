import { describe, expect, it } from 'vitest'
import { el, pageOf, responseOf, resultOf, SAMPLE, TABLE_LATEX } from '../test/fixtures'
import {
  buildExport,
  csvCell,
  exportFilename,
  rowsToCsv,
  toCsv,
  toJson,
  toMarkdown,
  toPlainText,
} from './exportResult'

describe('plain text export', () => {
  it('exports all readable text, tables as tab-separated rows, no pictures', () => {
    expect(toPlainText(SAMPLE)).toBe(
      'Supplies Order\n\nOrdered for the spring term.\n\nItem\tQuantity\nPencil\t40\n\nCheck stock\n\na+b\n',
    )
  })

  it('is empty for a result without text', () => {
    expect(toPlainText(resultOf([pageOf(0, [])]))).toBe('')
    expect(toPlainText(resultOf([]))).toBe('')
  })
})

describe('markdown export', () => {
  it('keeps headings, lists, tables, formulas and image descriptions', () => {
    const md = toMarkdown(SAMPLE)
    expect(md).toContain('# Supplies Order')
    expect(md).toContain('| Item | Quantity |\n| --- | --- |\n| Pencil | 40 |')
    expect(md).toContain('> **Image**: A school logo')
    expect(md).toContain('\n\n---\n\n- Check stock')
    expect(md).toContain('$$\na+b\n$$')
  })

  it('escapes pipes in table cells and keeps complex tables as source', () => {
    const pipes = resultOf([
      pageOf(0, [el('Table', String.raw`\begin{tabular}{ll} a|b & c \\ \end{tabular}`)]),
    ])
    expect(toMarkdown(pipes)).toContain('| a\\|b | c |')
    const complex = resultOf([
      pageOf(0, [el('Table', String.raw`\begin{tabular}{ll}\multicolumn{2}{c}{x}\end{tabular}`)]),
    ])
    expect(toMarkdown(complex)).toContain('```latex')
  })
})

describe('CSV export', () => {
  it('quotes and escapes cells (RFC 4180)', () => {
    expect(csvCell('plain')).toBe('plain')
    expect(csvCell('a,b')).toBe('"a,b"')
    expect(csvCell('say "hi"')).toBe('"say ""hi"""')
    expect(csvCell('two\nlines')).toBe('"two\nlines"')
  })

  it('stops spreadsheets running cells as formulas, but keeps negative numbers', () => {
    expect(csvCell('=SUM(A1:A2)')).toBe("'=SUM(A1:A2)")
    expect(csvCell('@cmd')).toBe("'@cmd")
    expect(csvCell('-5')).toBe('-5')
    expect(csvCell('+1.50')).toBe('+1.50')
    expect(csvCell('-12%')).toBe('-12%')
  })

  it('pads short rows so columns line up', () => {
    expect(rowsToCsv([['a', 'b'], ['c']])).toBe('a,b\r\nc,')
  })

  it('exports a single table as-is and several tables with title rows', () => {
    expect(toCsv(SAMPLE)).toBe('Item,Quantity\r\nPencil,40\r\n')
    const two = resultOf([
      pageOf(0, [el('Table', TABLE_LATEX)]),
      pageOf(1, [el('Table', TABLE_LATEX)]),
    ])
    expect(toCsv(two)).toBe(
      'Table 1 (page 1)\r\nItem,Quantity\r\nPencil,40\r\n\r\nTable 2 (page 2)\r\nItem,Quantity\r\nPencil,40\r\n',
    )
    expect(toCsv(resultOf([pageOf(0, [el('Text', 'no tables')])]))).toBe('')
  })
})

describe('JSON export', () => {
  it('contains the corrected result, the corrections with originals, and the simulated flag', () => {
    const response = responseOf(SAMPLE)
    const data = JSON.parse(
      toJson(response, { '0:1': 'Ordered for the autumn term.' }, new Date('2026-12-04T09:00:00Z')),
    )
    expect(data).toMatchObject({
      export_version: 1,
      exported_at: '2026-12-04T09:00:00.000Z',
      document: 'Invoice March.pdf',
      simulated: true,
      corrected: true,
      corrections: [
        {
          page: 1,
          original: 'Ordered for the spring term.',
          edited: 'Ordered for the autumn term.',
        },
      ],
    })
    expect(data.result.pages[0].elements[1].text).toBe('Ordered for the autumn term.')
    // The response itself is untouched.
    expect(response.result.pages[0].elements[1].text).toBe('Ordered for the spring term.')
  })
})

describe('export files', () => {
  it('names files after the upload and marks simulated results', () => {
    expect(exportFilename('Invoice March.pdf', 'txt', false)).toBe('Invoice March-ocr.txt')
    expect(exportFilename('Invoice March.pdf', 'json', true)).toBe(
      'Invoice March-ocr-simulated.json',
    )
    expect(exportFilename('../../evil<>.png', 'csv', false)).toBe('_evil_-ocr.csv')
    expect(exportFilename('.pdf', 'md', false)).toBe('document-ocr.md')
  })

  it('uses the corrected text in every format', () => {
    const response = responseOf(SAMPLE, false)
    const edits = {
      '0:2': String.raw`\begin{tabular}{ll} Item & Quantity \\ Pencil & 45 \\ \end{tabular}`,
    }
    for (const format of ['txt', 'md', 'csv', 'json'] as const) {
      const file = buildExport(format, response, edits)
      expect(file.content).toContain('45')
      expect(file.filename).toBe(`Invoice March-ocr.${format}`)
    }
  })
})
