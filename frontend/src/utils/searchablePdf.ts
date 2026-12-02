/**
 * Searchable PDF: the original pages with an invisible, selectable text layer taken from the
 * reviewed OCR result (the reviewer's corrections included).
 *
 * - PDF uploads: the original pages are kept exactly as they are (not re-rendered); text is added
 *   on top. Pages that already have a text layer (`text_layer_available`) are skipped, so search
 *   hits are not doubled.
 * - Images: each image becomes one page at its own size. JPG and PNG are embedded as they are;
 *   BMP and WebP are converted to PNG in the browser first. TIFF is not supported here (most
 *   browsers cannot decode it).
 * - Text is placed in each element's box (the OCR service gives one box per block, not per word,
 *   so search and copy work, but selecting a single word highlights the whole stretched block).
 *   It uses text render mode 3 (invisible), the standard way OCR text layers are written.
 * - Fonts: the PDF standard font (WinAnsi), which covers English and Malay including accents and
 *   typographic quotes. Other characters are simplified or replaced (see `toWinAnsi`).
 * - Mock results get a visible "Simulated OCR text" note on every page, because the sample text
 *   does not belong to the uploaded document.
 *
 * Loaded on demand (dynamic import) so pdf-lib is only downloaded when someone exports a PDF.
 */
import {
  PDFDocument,
  StandardFonts,
  TextRenderingMode,
  popGraphicsState,
  pushGraphicsState,
  rgb,
  setTextRenderingMode,
  type PDFFont,
  type PDFPage,
} from 'pdf-lib'
import type { OcrElement, OcrPage, OcrResult } from '../types/ocr'
import { usableBBox } from './bbox'
import { searchablePdfSupported } from './exportResult'
import { formulaToReadable } from './formula'
import { parseLatexTable } from './latexTable'

export interface SearchablePdfOptions {
  simulated: boolean
  /** Visible note on each page in mock mode (translated by the caller). */
  simulatedNote: string
}

export interface SearchablePdfResult {
  bytes: Uint8Array
  /** Pages that received a text layer. */
  pagesWithText: number
  /** Pages skipped because the PDF already has its own text there. */
  pagesSkipped: number
}

export class SearchablePdfError extends Error {
  readonly code: 'unsupported_format' | 'encrypted' | 'unreadable'

  constructor(code: SearchablePdfError['code']) {
    super(code)
    this.name = 'SearchablePdfError'
    this.code = code
  }
}

/** The text an element contributes to the layer (tables as rows, formulas in readable form). */
export function elementLayerText(element: OcrElement): string {
  switch (element.type) {
    case 'Picture':
      return element.text // text inside the image only; descriptions are not on the page
    case 'Table': {
      const rows = parseLatexTable(element.text)
      return rows ? rows.map((row) => row.join('  ')).join('\n') : element.text
    }
    case 'Formula':
      return element.text ? formulaToReadable(element.text) : ''
    default:
      return element.text
  }
}

/**
 * Makes text writable with the standard PDF font: characters it lacks are first simplified
 * (accents removed, typographic dashes kept where possible) and otherwise replaced with '?'.
 */
export function toWinAnsi(text: string, supported: ReadonlySet<number>): string {
  let out = ''
  for (const char of text.replace(/\r/g, '')) {
    const code = char.codePointAt(0)!
    if (char === '\n' || supported.has(code)) {
      out += char
      continue
    }
    const simplified = char.normalize('NFKD').replace(/[̀-ͯ]/g, '')
    out +=
      [...simplified].every((c) => supported.has(c.codePointAt(0)!)) && simplified
        ? simplified
        : '?'
  }
  return out
}

/** Writes one element's text invisibly inside its box on `page` (width × height in points). */
function drawElement(
  page: PDFPage,
  font: PDFFont,
  supported: ReadonlySet<number>,
  element: OcrElement,
) {
  const box = usableBBox(element.bbox)
  const text = toWinAnsi(elementLayerText(element), supported).trim()
  if (!box || !text) return false
  const { width: pageWidth, height: pageHeight } = page.getSize()
  const left = box.xmin * pageWidth
  const top = box.ymin * pageHeight
  const boxWidth = (box.xmax - box.xmin) * pageWidth
  const boxHeight = (box.ymax - box.ymin) * pageHeight
  const lines = text.split('\n').filter((line) => line.trim())
  const lineHeight = boxHeight / lines.length
  lines.forEach((line, index) => {
    // Fit each line to the box: as tall as its share of the box, narrow enough to fit its width.
    const natural = font.widthOfTextAtSize(line, 1) || 1
    const size = Math.max(1, Math.min(lineHeight * 0.85, boxWidth / natural, 72))
    const baseline = pageHeight - (top + lineHeight * (index + 1)) + lineHeight * 0.2
    page.drawText(line, { x: left, y: baseline, size, font })
  })
  return true
}

function addTextLayer(
  page: PDFPage,
  font: PDFFont,
  supported: ReadonlySet<number>,
  ocrPage: OcrPage,
) {
  // Render mode 3 = invisible: the text can be searched and selected but is never painted.
  page.pushOperators(pushGraphicsState(), setTextRenderingMode(TextRenderingMode.Invisible))
  let drawn = 0
  for (const element of ocrPage.elements) if (drawElement(page, font, supported, element)) drawn++
  page.pushOperators(popGraphicsState())
  return drawn > 0
}

function addSimulatedNote(
  page: PDFPage,
  font: PDFFont,
  note: string,
  supported: ReadonlySet<number>,
) {
  const { width } = page.getSize()
  const text = toWinAnsi(note, supported)
  const size = 8
  page.drawRectangle({ x: 0, y: 0, width, height: 14, color: rgb(0.93, 0.91, 1), opacity: 0.9 })
  page.drawText(text, { x: 6, y: 4, size, font, color: rgb(0.36, 0.2, 0.62) })
}

type ImageKind = 'png' | 'jpeg' | 'convert' | 'unsupported'

function imageKind(file: File): ImageKind {
  const name = file.name.toLowerCase()
  if (name.endsWith('.png')) return 'png'
  if (name.endsWith('.jpg') || name.endsWith('.jpeg')) return 'jpeg'
  if (name.endsWith('.bmp') || name.endsWith('.webp')) return 'convert'
  return 'unsupported'
}

/** Whether a searchable PDF can be made from this file in this browser (TIFF cannot). */
export const canMakeSearchablePdf = searchablePdfSupported

/** BMP/WebP → PNG bytes via the browser's own decoder. */
async function convertToPng(file: File): Promise<Uint8Array> {
  const bitmap = await createImageBitmap(file)
  const canvas = document.createElement('canvas')
  canvas.width = bitmap.width
  canvas.height = bitmap.height
  canvas.getContext('2d')!.drawImage(bitmap, 0, 0)
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
  if (!blob) throw new SearchablePdfError('unreadable')
  return new Uint8Array(await blob.arrayBuffer())
}

export async function buildSearchablePdf(
  file: File,
  result: OcrResult,
  options: SearchablePdfOptions,
): Promise<SearchablePdfResult> {
  const bytes = new Uint8Array(await file.arrayBuffer())
  const isPdf = file.name.toLowerCase().endsWith('.pdf')
  let doc: PDFDocument
  if (isPdf) {
    try {
      doc = await PDFDocument.load(bytes, { updateMetadata: false })
    } catch (error) {
      throw new SearchablePdfError(/encrypt/i.test(String(error)) ? 'encrypted' : 'unreadable')
    }
  } else {
    const kind = imageKind(file)
    if (kind === 'unsupported') throw new SearchablePdfError('unsupported_format')
    doc = await PDFDocument.create()
    const image =
      kind === 'jpeg'
        ? await doc.embedJpg(bytes)
        : await doc.embedPng(kind === 'png' ? bytes : await convertToPng(file))
    // 96 dpi: one image pixel = 0.75 pt, so the page prints at the image's natural size.
    const width = image.width * 0.75
    const height = image.height * 0.75
    doc.addPage([width, height]).drawImage(image, { x: 0, y: 0, width, height })
  }

  const font = await doc.embedFont(StandardFonts.Helvetica)
  const supported = new Set(font.getCharacterSet())
  let pagesWithText = 0
  let pagesSkipped = 0
  doc.getPages().forEach((page, index) => {
    const ocrPage = result.pages.find((p) => p.page_number === index)
    if (ocrPage && isPdf && ocrPage.text_layer_available) {
      pagesSkipped++
    } else if (ocrPage && addTextLayer(page, font, supported, ocrPage)) {
      pagesWithText++
    }
    if (options.simulated) addSimulatedNote(page, font, options.simulatedNote, supported)
  })
  doc.setProducer('OCR Platform')
  return { bytes: await doc.save(), pagesWithText, pagesSkipped }
}
