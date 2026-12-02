import { unzipSync, strFromU8 } from 'fflate'
import { describe, expect, it } from 'vitest'
import { el, pageOf, resultOf, SAMPLE, TABLE_LATEX } from '../test/fixtures'
import { buildDocx, pngSize, type DocxOptions } from './docxExport'

// 2 × 1 transparent PNG.
const PNG = Uint8Array.from(
  atob(
    'iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAYAAAD0In+KAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=',
  ),
  (c) => c.charCodeAt(0),
)

const options = (overrides: Partial<DocxOptions> = {}): DocxOptions => ({
  title: 'Invoice March.pdf',
  simulated: false,
  labels: {
    simulatedNote: 'Simulated OCR result (mock mode).',
    imageDescription: 'Description: ',
    textInImage: 'Text in the image: ',
    imageMissing: '[Image not available]',
  },
  loadImage: async () => PNG,
  ...overrides,
})

async function open(blob: Blob) {
  const files = unzipSync(new Uint8Array(await blob.arrayBuffer()))
  return { xml: strFromU8(files['word/document.xml']), files }
}

describe('Word export', () => {
  it('writes headings, lists, tables, formulas and text in reading order', async () => {
    const { xml } = await open(await buildDocx(SAMPLE, options()))
    expect(xml).toContain('Supplies Order')
    expect(xml).toMatch(/w:pStyle w:val="Title"/)
    expect(xml).toContain('Ordered for the spring term.')
    expect(xml).toContain('<w:tbl>')
    expect(xml).toContain('Pencil')
    expect(xml).toMatch(/a ?\+ ?b/) // the formula, in readable form
    expect(xml).toMatch(/w:numPr/) // the list item is a Word bullet
    expect(xml.indexOf('Supplies Order')).toBeLessThan(xml.indexOf('Check stock'))
  })

  it('starts each OCR page on a new Word page', async () => {
    const { xml } = await open(await buildDocx(SAMPLE, options()))
    expect(xml.match(/w:br w:type="page"/g)).toHaveLength(1)
  })

  it('embeds picture crops with their description', async () => {
    const result = resultOf([
      pageOf(0, [
        el('Picture', '', {
          description: 'A school logo',
          image_url: '/media/job-1/picture_0.png',
        }),
      ]),
    ])
    const { xml, files } = await open(await buildDocx(result, options()))
    expect(Object.keys(files).some((f) => f.startsWith('word/media/'))).toBe(true)
    expect(xml).toContain('A school logo')
  })

  it('says so when a picture cannot be loaded', async () => {
    const result = resultOf([
      pageOf(0, [el('Picture', '', { image_url: '/media/job-1/picture_0.png' })]),
    ])
    const { xml } = await open(await buildDocx(result, options({ loadImage: async () => null })))
    expect(xml).toContain('[Image not available]')
  })

  it('opens mock results with the simulated notice', async () => {
    const { xml } = await open(await buildDocx(SAMPLE, options({ simulated: true })))
    expect(xml.indexOf('Simulated OCR result (mock mode).')).toBeLessThan(
      xml.indexOf('Supplies Order'),
    )
  })

  it('keeps OCR text exactly, including Malay', async () => {
    const result = resultOf([
      pageOf(0, [el('Text', 'Jumlah Bayaran RM 4,500'), el('Table', TABLE_LATEX)]),
    ])
    expect((await open(await buildDocx(result, options()))).xml).toContain(
      'Jumlah Bayaran RM 4,500',
    )
  })
})

describe('pngSize', () => {
  it('reads the size from the header, and rejects anything else', () => {
    expect(pngSize(PNG)).toEqual({ width: 2, height: 1 })
    expect(pngSize(new Uint8Array([1, 2, 3]))).toBeNull()
  })
})
