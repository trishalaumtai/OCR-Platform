/**
 * Page counts in the browser, so a batch can show its total pages (and refuse a document over the
 * page limit) before anything is uploaded. The server counts again and its count is the one that
 * is charged: anything in the browser can be bypassed.
 *
 * A PDF is opened with PDF.js, reading only its page tree (no page is drawn); a TIFF has one page
 * per frame (its image directories are counted, as the backend does); every other image is one page.
 * Returns null when the count cannot be read: the server then decides.
 */
import { documentOptions, loadPdfJs } from '../lib/pdf'
import { formatOf } from './fileValidation'

/** Mirrors backend MAX_COUNTED_PAGES: a file claiming more is not counted. */
const MAX_COUNTED = 10_000

export async function countPages(file: File): Promise<number | null> {
  const format = formatOf(file.name)
  if (!format) return null
  try {
    if (format === 'pdf') return await pdfPages(file)
    if (format === 'tiff') return tiffFrames(new DataView(await file.arrayBuffer()))
    return 1
  } catch {
    return null
  }
}

async function pdfPages(file: File): Promise<number | null> {
  const pdfjs = await loadPdfJs()
  const task = pdfjs.getDocument(documentOptions(new Uint8Array(await file.arrayBuffer())))
  try {
    const document = await task.promise
    return document.numPages
  } finally {
    void task.destroy()
  }
}

/** Frames of a classic TIFF, following the chain of image directories; null if it is broken. */
export function tiffFrames(view: DataView): number | null {
  if (view.byteLength < 8) return null
  const order = String.fromCharCode(view.getUint8(0), view.getUint8(1))
  if (order !== 'II' && order !== 'MM') return null
  const little = order === 'II'
  if (view.getUint16(2, little) !== 42) return null
  let offset = view.getUint32(4, little)
  const seen = new Set<number>()
  while (offset) {
    if (seen.has(offset) || offset + 2 > view.byteLength || seen.size >= MAX_COUNTED) return null
    seen.add(offset)
    const entries = view.getUint16(offset, little)
    const next = offset + 2 + entries * 12
    if (next + 4 > view.byteLength) return null
    offset = view.getUint32(next, little)
  }
  return seen.size || null
}
