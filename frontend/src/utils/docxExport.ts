/**
 * Word (.docx) export of the reviewed result (the reviewer's corrections included).
 *
 * Headings become Word headings, list items Word bullets, tables real Word tables, formulas their
 * readable form, and pictures the crop image (fetched through the platform's media proxy; a
 * placeholder in mock mode) with the description underneath. Each OCR page starts a new Word page.
 * Mock results open with a visible "simulated" notice.
 *
 * Loaded on demand (dynamic import) so the `docx` library is only downloaded when it is used.
 */
import {
  AlignmentType,
  Document,
  HeadingLevel,
  ImageRun,
  Packer,
  PageBreak,
  Paragraph,
  ShadingType,
  Table,
  TableCell,
  TableRow,
  TextRun,
  WidthType,
} from 'docx'
import type { OcrElement, OcrResult } from '../types/ocr'
import { formulaToReadable } from './formula'
import { padRows, parseLatexTable } from './latexTable'
import { mediaUrl } from './media'

/** Words the document itself contains, in the interface language (passed in by the caller). */
export interface DocxLabels {
  simulatedNote: string
  imageDescription: string
  textInImage: string
  imageMissing: string
}

export interface DocxOptions {
  title: string
  simulated: boolean
  labels: DocxLabels
  /** Loads a picture crop; defaults to fetching it from the platform's proxy. */
  loadImage?: (url: string) => Promise<Uint8Array | null>
}

/** Width and height from a PNG header (the proxy always serves PNG). */
export function pngSize(bytes: Uint8Array): { width: number; height: number } | null {
  if (bytes.length < 24 || bytes[0] !== 0x89 || bytes[1] !== 0x50) return null
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  return { width: view.getUint32(16), height: view.getUint32(20) }
}

async function fetchImage(url: string): Promise<Uint8Array | null> {
  try {
    const response = await fetch(url, { credentials: 'include' })
    return response.ok ? new Uint8Array(await response.arrayBuffer()) : null
  } catch {
    return null
  }
}

/** Plain text with its line breaks kept as Word line breaks. */
function runs(
  text: string,
  style: { italics?: boolean; bold?: boolean; size?: number; color?: string; font?: string } = {},
) {
  return text
    .split('\n')
    .map((line, index) => new TextRun({ text: line, break: index > 0 ? 1 : 0, ...style }))
}

function tableFor(rows: string[][]): Table {
  const [header, ...body] = padRows(rows)
  const cell = (text: string, bold: boolean) =>
    new TableCell({ children: [new Paragraph({ children: [new TextRun({ text, bold })] })] })
  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    rows: [
      new TableRow({ tableHeader: true, children: header.map((text) => cell(text, true)) }),
      ...body.map((row) => new TableRow({ children: row.map((text) => cell(text, false)) })),
    ],
  })
}

/** Largest picture width in the document, in pixels at 96 dpi (about 15.9 cm). */
const MAX_IMAGE_WIDTH = 600

async function pictureBlocks(
  element: OcrElement,
  options: DocxOptions,
): Promise<(Paragraph | Table)[]> {
  const blocks: Paragraph[] = []
  const url = mediaUrl(element.image_url)
  const data = url ? await (options.loadImage ?? fetchImage)(url) : null
  const size = data ? pngSize(data) : null
  if (data && size) {
    const scale = Math.min(1, MAX_IMAGE_WIDTH / size.width)
    blocks.push(
      new Paragraph({
        children: [
          new ImageRun({
            type: 'png',
            data,
            transformation: {
              width: Math.round(size.width * scale),
              height: Math.round(size.height * scale),
            },
            altText: { name: 'image', title: 'image', description: element.description || '' },
          }),
        ],
      }),
    )
  } else if (element.image_url) {
    blocks.push(
      new Paragraph({
        children: runs(options.labels.imageMissing, { italics: true, color: '78716C' }),
      }),
    )
  }
  if (element.description) {
    blocks.push(
      new Paragraph({
        children: [
          new TextRun({ text: options.labels.imageDescription, bold: true }),
          ...runs(element.description, { italics: true }),
        ],
      }),
    )
  }
  if (element.text) {
    blocks.push(
      new Paragraph({
        children: [
          new TextRun({ text: options.labels.textInImage, bold: true }),
          ...runs(element.text),
        ],
      }),
    )
  }
  return blocks
}

async function elementBlocks(
  element: OcrElement,
  options: DocxOptions,
): Promise<(Paragraph | Table)[]> {
  const text = element.text.trim()
  switch (element.type) {
    case 'Title':
      return text ? [new Paragraph({ heading: HeadingLevel.TITLE, children: runs(text) })] : []
    case 'Section-header':
      return text ? [new Paragraph({ heading: HeadingLevel.HEADING_1, children: runs(text) })] : []
    case 'Caption':
      return text ? [new Paragraph({ children: runs(text, { italics: true }) })] : []
    case 'Formula':
      return text
        ? [
            new Paragraph({
              alignment: AlignmentType.CENTER,
              children: runs(formulaToReadable(element.text), { font: 'Cambria Math' }),
            }),
          ]
        : []
    case 'Table': {
      const rows = parseLatexTable(element.text)
      if (rows) return [tableFor(rows), new Paragraph({ children: [] })]
      return text
        ? [new Paragraph({ children: runs(text, { font: 'Courier New', size: 18 }) })]
        : []
    }
    case 'Picture':
      return pictureBlocks(element, options)
    default: {
      if (!text) return []
      const raw = element.raw_type?.toLowerCase() ?? ''
      if (raw === 'list-item')
        return [new Paragraph({ bullet: { level: 0 }, children: runs(text) })]
      if (raw === 'page-header' || raw === 'page-footer' || raw === 'footnote') {
        return [new Paragraph({ children: runs(text, { size: 16, color: '78716C' }) })]
      }
      return [new Paragraph({ children: runs(text) })]
    }
  }
}

export async function buildDocx(result: OcrResult, options: DocxOptions): Promise<Blob> {
  const children: (Paragraph | Table)[] = []
  if (options.simulated) {
    children.push(
      new Paragraph({
        shading: { type: ShadingType.CLEAR, fill: 'EDE9FE', color: 'auto' },
        children: runs(options.labels.simulatedNote, { color: '5B21B6', bold: true }),
      }),
    )
  }
  for (const [index, page] of result.pages.entries()) {
    if (index > 0) children.push(new Paragraph({ children: [new PageBreak()] }))
    for (const element of page.elements) children.push(...(await elementBlocks(element, options)))
  }
  const doc = new Document({
    title: options.title,
    creator: 'OCR Platform',
    sections: [{ children }],
  })
  return Packer.toBlob(doc)
}
