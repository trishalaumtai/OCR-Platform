/**
 * What the document holds for the formats that depend on it, counted from the stored result the
 * same way the server's exporters do: tables (every Table element), tables readable as a grid
 * (what CSV can contain), pictures with an image (what the pictures ZIP contains) and formulas.
 */
import type { OcrResult } from '../types/ocr'
import { parseLatexTable } from './latexTable'
import { isTinyPicture } from './pictures'

export interface ExportCounts {
  tables: number
  gridTables: number
  pictures: number
  formulas: number
}

export function exportCounts(result: OcrResult | null | undefined): ExportCounts {
  const counts: ExportCounts = { tables: 0, gridTables: 0, pictures: 0, formulas: 0 }
  for (const page of result?.pages ?? []) {
    for (const element of page.elements) {
      if (element.type === 'Table') {
        counts.tables++
        if (parseLatexTable(element.text)) counts.gridTables++
      } else if (element.type === 'Picture' && element.image_url && !isTinyPicture(element))
        counts.pictures++ // icons are left out of the exports
      else if (element.type === 'Formula' && element.text.trim()) counts.formulas++
    }
  }
  return counts
}

/** The menu line for an available format that has something to count, as [key, values]. */
export function countHint(
  format: string,
  counts: ExportCounts,
): [string, Record<string, number>] | null {
  if (format === 'xlsx' && counts.tables > 0)
    return ['export.counts.xlsx', { count: counts.tables }]
  if (format === 'csv' && counts.gridTables > 0)
    return ['export.counts.csv', { count: counts.gridTables }]
  if (format === 'images' && counts.pictures > 0)
    return ['export.counts.images', { count: counts.pictures }]
  if (format === 'tex' && counts.formulas > 0)
    return ['export.counts.tex', { count: counts.formulas }]
  return null
}
