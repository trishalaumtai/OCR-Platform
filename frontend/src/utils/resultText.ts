import type { OcrElement, OcrPage, OcrResult } from '../types/ocr'
import {
  parseLatexTable,
  parseLatexTableGrid,
  stripFormulaDelimiters,
  type Merge,
} from './latexTable'

/** One element as plain text, or null if it has no readable text (e.g. a picture). */
function elementToPlainText(element: OcrElement): string | null {
  switch (element.type) {
    case 'Picture':
      return null
    case 'Formula':
      return element.text ? stripFormulaDelimiters(element.text) : null
    case 'Table': {
      const rows = parseLatexTable(element.text)
      return rows ? rows.map((row) => row.join('\t')).join('\n') : element.text || null
    }
    default:
      return element.text || null
  }
}

export function pageToPlainText(page: OcrPage): string {
  return page.elements
    .map(elementToPlainText)
    .filter((text): text is string => Boolean(text))
    .join('\n\n')
}

export function documentToPlainText(result: OcrResult): string {
  return result.pages.map(pageToPlainText).join('\n\n')
}

export interface FoundTable {
  pageNumber: number // 1-based, for display
  caption: string | null
  rows: string[][] | null // null = could not be read as a table
  /** Merged cells of `rows` (see parseLatexTableGrid). */
  merges: Merge[]
  latex: string
}

/** All tables, with the caption directly before each one when there is one. */
export function collectTables(result: OcrResult): FoundTable[] {
  const tables: FoundTable[] = []
  for (const page of result.pages) {
    page.elements.forEach((element, index) => {
      if (element.type !== 'Table') return
      const previous = page.elements[index - 1]
      const grid = parseLatexTableGrid(element.text)
      tables.push({
        pageNumber: page.page_number + 1,
        caption: previous?.type === 'Caption' ? previous.text : null,
        rows: grid?.rows ?? null,
        merges: grid?.merges ?? [],
        latex: element.text,
      })
    })
  }
  return tables
}
