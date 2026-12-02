/**
 * Client-side export of the reviewed result (the OCR result with the reviewer's corrections).
 *
 * Every function here is pure: it turns data into file contents. `downloadFile` is the only part
 * that touches the browser. Nothing is sent to the backend; the files are built in the browser.
 */
import type { OcrElement, OcrResult, ProcessDocumentResponse } from '../types/ocr'
import { applyEdits, listEdits, type ElementEdits } from './edits'
import { parseLatexTable, padRows, stripFormulaDelimiters } from './latexTable'
import { collectTables, documentToPlainText, type FoundTable } from './resultText'

/** Formats this platform can export today. DOCX and XLSX are planned (see docs/ARCHITECTURE.md). */
/** Formats built as text by `buildExport`. */
export type TextExport = 'txt' | 'md' | 'json' | 'csv'
/** Every format the export menu offers. Word and PDF are built by their own (lazy) modules. */
export type SupportedExport = TextExport | 'docx' | 'pdf'

export const MIME: Record<SupportedExport, string> = {
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  pdf: 'application/pdf',
  txt: 'text/plain;charset=utf-8',
  md: 'text/markdown;charset=utf-8',
  csv: 'text/csv;charset=utf-8',
  json: 'application/json;charset=utf-8',
}

// ── Plain text ──────────────────────────────────────────────────────────────

export function toPlainText(result: OcrResult): string {
  const text = documentToPlainText(result)
  return text ? `${text}\n` : ''
}

// ── Markdown ────────────────────────────────────────────────────────────────

function markdownTable(rows: string[][]): string {
  const [header, ...body] = padRows(rows)
  const line = (cells: string[]) =>
    `| ${cells.map((c) => c.replace(/\|/g, '\\|') || ' ').join(' | ')} |`
  return [line(header), line(header.map(() => '---')), ...body.map(line)].join('\n')
}

function elementToMarkdown(element: OcrElement): string | null {
  const text = element.text.trim()
  switch (element.type) {
    case 'Title':
      return text ? `# ${text}` : null
    case 'Section-header':
      return text ? `## ${text}` : null
    case 'Caption':
      return text ? `*${text}*` : null
    case 'Formula':
      return text ? `$$\n${stripFormulaDelimiters(text)}\n$$` : null
    case 'Table': {
      const rows = parseLatexTable(element.text)
      if (rows) return markdownTable(rows)
      return text ? `\`\`\`latex\n${text}\n\`\`\`` : null
    }
    case 'Picture': {
      const parts = ['> **Image**' + (element.description ? `: ${element.description}` : '')]
      if (text) parts.push(`>\n> Text in the image: ${text}`)
      return parts.join('\n')
    }
    default:
      if (!text) return null
      return element.raw_type?.toLowerCase() === 'list-item' ? `- ${text}` : text
  }
}

export function toMarkdown(result: OcrResult): string {
  const pages = result.pages
    .map((page) => page.elements.map(elementToMarkdown).filter(Boolean).join('\n\n'))
    .filter(Boolean)
  return pages.length > 0 ? `${pages.join('\n\n---\n\n')}\n` : ''
}

// ── CSV ─────────────────────────────────────────────────────────────────────

/**
 * One CSV cell. Quotes are doubled and the cell is quoted when needed (RFC 4180). A cell that a
 * spreadsheet would run as a formula (starting with =, +, -, @) gets a leading apostrophe, unless
 * it is just a number such as "-5", so an opened export can never execute anything.
 */
export function csvCell(value: string): string {
  let cell = value
  if (/^[=+\-@\t\r]/.test(cell) && !/^[+-]?\d[\d,.\s]*%?$/.test(cell)) cell = `'${cell}`
  return /[",\n\r]/.test(cell) ? `"${cell.replace(/"/g, '""')}"` : cell
}

export function rowsToCsv(rows: string[][]): string {
  return padRows(rows)
    .map((row) => row.map(csvCell).join(','))
    .join('\r\n')
}

/** Tables that could be read as a grid (complex layouts cannot be exported as CSV). */
export function csvTables(result: OcrResult): FoundTable[] {
  return collectTables(result).filter((table) => table.rows && table.rows.length > 0)
}

/**
 * All readable tables in one CSV. A single table is exported as-is; several are placed one under
 * another, each with a "Table N (page P)" title row and a blank line between them.
 */
export function toCsv(result: OcrResult): string {
  const tables = csvTables(result)
  if (tables.length === 0) return ''
  if (tables.length === 1) return `${rowsToCsv(tables[0].rows!)}\r\n`
  return (
    tables
      .map((table, i) => {
        const title = `Table ${i + 1} (page ${table.pageNumber})${table.caption ? `: ${table.caption}` : ''}`
        return `${csvCell(title)}\r\n${rowsToCsv(table.rows!)}`
      })
      .join('\r\n\r\n') + '\r\n'
  )
}

// ── JSON ────────────────────────────────────────────────────────────────────

/**
 * The reviewed result plus everything needed to trust it: whether it was simulated, which goal
 * produced it, and every correction with the OCR's original text.
 */
export function toJson(
  response: ProcessDocumentResponse,
  edits: ElementEdits,
  exportedAt = new Date(),
): string {
  const corrections = listEdits(response.result, edits)
  const data = {
    export_version: 1,
    exported_at: exportedAt.toISOString(),
    document: response.uploaded_file.filename,
    simulated: response.simulated,
    source: response.source,
    mock_scenario: response.mock_scenario,
    goal: response.goal,
    corrected: corrections.length > 0,
    corrections,
    result: applyEdits(response.result, edits),
  }
  return `${JSON.stringify(data, null, 2)}\n`
}

// ── Files ───────────────────────────────────────────────────────────────────

/**
 * "invoice.pdf" → "invoice-ocr.txt" (or "invoice-ocr-simulated.txt" for mock results, so a sample
 * result can never be mistaken for a real reading of the document once it leaves the platform).
 */
export function exportFilename(
  uploadedName: string,
  format: SupportedExport,
  simulated: boolean,
): string {
  const base =
    uploadedName
      .replace(/\.[^.]+$/, '')
      .replace(/[^\w\- ]+/g, '_')
      .trim() || 'document'
  return `${base}-ocr${simulated ? '-simulated' : ''}.${format}`
}

/** Builds the file for one format from the response and the current corrections. */
export function buildExport(
  format: TextExport,
  response: ProcessDocumentResponse,
  edits: ElementEdits,
): { filename: string; content: string; mime: string } {
  const reviewed = applyEdits(response.result, edits)
  const content =
    format === 'txt'
      ? toPlainText(reviewed)
      : format === 'md'
        ? toMarkdown(reviewed)
        : format === 'csv'
          ? toCsv(reviewed)
          : toJson(response, edits)
  return {
    filename: exportFilename(response.uploaded_file.filename, format, response.simulated),
    content,
    mime: MIME[format],
  }
}

/** Saves text as a file through the browser's normal download. */
export function downloadFile(filename: string, content: string, mime: string): void {
  // A byte-order mark lets Excel open UTF-8 CSV files with accents and symbols intact.
  const parts = mime.startsWith('text/csv') ? ['\uFEFF', content] : [content]
  downloadBlob(filename, new Blob(parts, { type: mime }))
}

/**
 * Whether a searchable PDF can be made from the uploaded file in the browser. TIFF cannot (most
 * browsers cannot decode it). Kept here, not in searchablePdf.ts, so checking it does not load pdf-lib.
 */
export function searchablePdfSupported(file: File | null): boolean {
  if (!file) return false
  return /\.(pdf|png|jpe?g|bmp|webp)$/i.test(file.name)
}

/** Saves a ready-made file (Word, PDF) through the browser's normal download. */
export function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  document.body.append(link)
  link.click()
  link.remove()
  // Give the browser a moment to start the download before the URL is released.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
