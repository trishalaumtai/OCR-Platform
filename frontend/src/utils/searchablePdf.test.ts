import { PDFDocument, StandardFonts } from 'pdf-lib'
import { getDocument, OPS } from 'pdfjs-dist/legacy/build/pdf.mjs'
import { describe, expect, it } from 'vitest'
import { el, pageOf, resultOf } from '../test/fixtures'
import type { OcrResult } from '../types/ocr'
import {
  buildSearchablePdf,
  canMakeSearchablePdf,
  elementLayerText,
  toWinAnsi,
} from './searchablePdf'

/** A two-page PDF whose pages say "Original page N" (stands in for an uploaded scan). */
async function sourcePdf(): Promise<File> {
  const doc = await PDFDocument.create()
  const font = await doc.embedFont(StandardFonts.Helvetica)
  for (const n of [1, 2])
    doc.addPage([600, 800]).drawText(`Original page ${n}`, { x: 50, y: 700, size: 20, font })
  return new File([(await doc.save()) as BlobPart], 'scan.pdf', { type: 'application/pdf' })
}

/** Text that PDF.js can extract from each page (what search and copy will see). */
async function extract(bytes: Uint8Array): Promise<string[]> {
  const pdf = await getDocument({
    data: bytes.slice(),
    useSystemFonts: false,
  }).promise
  const pages: string[] = []
  for (let i = 1; i <= pdf.numPages; i++) {
    const content = await (await pdf.getPage(i)).getTextContent()
    pages.push(content.items.map((item) => ('str' in item ? item.str : '')).join(' '))
  }
  return pages
}

const result: OcrResult = resultOf([
  pageOf(0, [el('Title', 'Jumlah Bayaran RM 4,500'), el('Text', 'Line one\nLine two')]),
  { ...pageOf(1, [el('Text', 'Should be skipped')]), text_layer_available: true },
])

describe('searchable PDF', () => {
  it('adds the OCR text to the original pages, keeping what was there', async () => {
    const pdf = await buildSearchablePdf(await sourcePdf(), result, {
      simulated: false,
      simulatedNote: '',
    })
    const pages = await extract(pdf.bytes)
    expect(pages).toHaveLength(2)
    expect(pages[0]).toContain('Original page 1')
    expect(pages[0]).toContain('Jumlah Bayaran RM 4,500')
    expect(pages[0]).toContain('Line one')
    expect(pages[0]).toContain('Line two')
    expect(pdf.pagesWithText).toBe(1)
  })

  it('skips pages that already have a text layer, so search hits are not doubled', async () => {
    const pdf = await buildSearchablePdf(await sourcePdf(), result, {
      simulated: false,
      simulatedNote: '',
    })
    const pages = await extract(pdf.bytes)
    expect(pages[1]).toContain('Original page 2')
    expect(pages[1]).not.toContain('Should be skipped')
    expect(pdf.pagesSkipped).toBe(1)
  })

  it('marks every page of a mock result as simulated', async () => {
    const pdf = await buildSearchablePdf(await sourcePdf(), result, {
      simulated: true,
      simulatedNote: 'Simulated OCR text (mock mode)',
    })
    const pages = await extract(pdf.bytes)
    expect(pages.every((p) => p.includes('Simulated OCR text (mock mode)'))).toBe(true)
  })

  it('writes the layer with the invisible text render mode', async () => {
    const pdf = await buildSearchablePdf(await sourcePdf(), result, {
      simulated: false,
      simulatedNote: '',
    })
    // Ask PDF.js how page 1 is drawn: render mode 3 (invisible) must be set before text is shown.
    const doc = await getDocument({ data: pdf.bytes.slice() }).promise
    const ops = await (await doc.getPage(1)).getOperatorList()
    const modes = ops.fnArray
      .map((fn, i) => (fn === OPS.setTextRenderingMode ? ops.argsArray[i][0] : null))
      .filter((mode) => mode !== null)
    expect(modes).toContain(3)
    const firstInvisible = ops.fnArray.findIndex(
      (fn, i) => fn === OPS.setTextRenderingMode && ops.argsArray[i][0] === 3,
    )
    expect(ops.fnArray.indexOf(OPS.showText, firstInvisible)).toBeGreaterThan(firstInvisible)
  })

  it('turns a PNG into a one-page searchable PDF at its own size', async () => {
    const png = Uint8Array.from(
      atob(
        'iVBORw0KGgoAAAANSUhEUgAAAMgAAABkCAIAAABM5OhcAAAAP0lEQVR42u3BAQ0AAADCoPdPbQ8HFAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAH8GagwAAWT8zdIAAAAASUVORK5CYII=',
      ),
      (c) => c.charCodeAt(0),
    )
    const file = new File([png], 'photo.png', { type: 'image/png' })
    const pdf = await buildSearchablePdf(
      file,
      resultOf([pageOf(0, [el('Text', 'Hello from a photo')])]),
      {
        simulated: false,
        simulatedNote: '',
      },
    )
    const doc = await PDFDocument.load(pdf.bytes)
    expect(doc.getPageCount()).toBe(1)
    expect(doc.getPage(0).getSize()).toEqual({ width: 150, height: 75 })
    expect((await extract(pdf.bytes))[0]).toContain('Hello from a photo')
  })

  it('refuses formats it cannot read', async () => {
    expect(canMakeSearchablePdf(new File([], 'scan.tiff'))).toBe(false)
    expect(canMakeSearchablePdf(new File([], 'scan.pdf'))).toBe(true)
    expect(canMakeSearchablePdf(null)).toBe(false)
    await expect(
      buildSearchablePdf(new File(['not a pdf'], 'broken.pdf'), result, {
        simulated: false,
        simulatedNote: '',
      }),
    ).rejects.toMatchObject({ code: 'unreadable' })
  })
})

describe('layer text', () => {
  it('uses table rows and readable formulas, and only text inside pictures', () => {
    expect(
      elementLayerText(el('Table', String.raw`\begin{tabular}{ll} A & B \\ \end{tabular}`)),
    ).toBe('A  B')
    expect(elementLayerText(el('Formula', String.raw`\(x^2\)`))).toBe('x²')
    expect(elementLayerText(el('Picture', 'STOP', { description: 'A red sign' }))).toBe('STOP')
  })

  it('keeps Malay and accented text, simplifies or replaces the rest', () => {
    const supported = new Set(
      [...'abcdefghijklmnopqrstuvwxyz ABCJRM0123456789,.é’–'].map((c) => c.codePointAt(0)!),
    )
    expect(toWinAnsi('Jumlah RM 4,500', supported)).toBe('Jumlah RM 4,500')
    expect(toWinAnsi('café – ’', supported)).toBe('café – ’')
    expect(toWinAnsi('ă', supported)).toBe('a')
    expect(toWinAnsi('√ 中', supported)).toBe('? ?')
  })
})
