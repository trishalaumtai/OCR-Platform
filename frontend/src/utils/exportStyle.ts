/**
 * The presentation preset for the styled exports (Word, Excel, HTML): "professional" (navy
 * headers, teal accents, banded rows), "minimal" (black and white, for printing and formal
 * submission) or "original" (the document's own structure, little added styling). It never
 * changes the values in the file. Remembered in this browser.
 */
import type { BatchExportFormat } from '../types/ocr'

export const EXPORT_STYLES = ['professional', 'minimal', 'original'] as const
export type ExportStyle = (typeof EXPORT_STYLES)[number]
export const DEFAULT_EXPORT_STYLE: ExportStyle = 'professional'

/** Formats the preset applies to; the others (PDF, CSV, TXT, JSON...) are never styled. */
export const STYLED_FORMATS: readonly BatchExportFormat[] = ['docx', 'xlsx', 'html']

const KEY = 'ocr.exportStyle'

export function getExportStyle(): ExportStyle {
  try {
    const stored = localStorage.getItem(KEY)
    return (EXPORT_STYLES as readonly string[]).includes(stored ?? '')
      ? (stored as ExportStyle)
      : DEFAULT_EXPORT_STYLE
  } catch {
    return DEFAULT_EXPORT_STYLE // storage blocked
  }
}

export function setExportStyle(style: ExportStyle): void {
  try {
    localStorage.setItem(KEY, style)
  } catch {
    // storage blocked: the choice lasts until the page is closed
  }
}
