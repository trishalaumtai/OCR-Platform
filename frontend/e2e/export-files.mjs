/**
 * Word and searchable PDF exports, downloaded from the real app and opened to check their contents
 * (Word: the document XML and embedded images; PDF: text extracted with PDF.js). Run with `npm run e2e`.
 */
import { strFromU8, unzipSync } from 'fflate'
import fs from 'node:fs'
import { getDocument } from 'pdfjs-dist/legacy/build/pdf.mjs'
import { start, wait } from './lib.mjs'

const s = await start('export-files')
const { page, check, waitText, exportAs, menuItems, processScenario, setValue, clickByText } = s

async function pdfText(bytes) {
  const pdf = await getDocument({ data: new Uint8Array(bytes), useSystemFonts: false }).promise
  const pages = []
  for (let i = 1; i <= pdf.numPages; i++) {
    const content = await (await pdf.getPage(i)).getTextContent()
    pages.push(content.items.map((item) => item.str ?? '').join(' '))
  }
  return pages
}
const docx = (file) => {
  const files = unzipSync(new Uint8Array(file.content))
  return {
    xml: strFromU8(files['word/document.xml']),
    media: Object.keys(files).filter((f) => f.startsWith('word/media/')),
  }
}

// ── Word, recommended for "Editable copy" ───────────────────────────────────
await processScenario('standard', { goal: 'Editable copy' })
const items = await menuItems()
check(
  'menu offers Word and Searchable PDF first',
  items[0]?.label === 'Word (.docx)' && items[1]?.label === 'Searchable PDF (.pdf)',
  JSON.stringify(items.map((i) => i.label)),
)
check(
  'Word is recommended for "Editable copy"',
  await page.evaluate(async () => {
    document.querySelector('button[aria-haspopup=menu]').click()
    await new Promise((r) => setTimeout(r, 150))
    const first = document.querySelector('[role=menuitem]')?.innerText ?? ''
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    return /Recommended/i.test(first)
  }),
)
await wait(200)

// Correct the title first: exports must use the corrected text.
await page.click('button[aria-label^="Correct this"]')
await page.waitForSelector('textarea')
await setValue('textarea', 'Corrected Library Notice')
await clickByText('button', 'Save correction')
await wait(200)

const word = await exportAs('Word')
check(
  'Word: downloaded with a simulated file name',
  /-ocr-simulated\.docx$/.test(word?.name ?? ''),
  word?.name,
)
const wordDoc = word ? docx(word) : { xml: '', media: [] }
check(
  'Word: corrected title, as a Word title',
  wordDoc.xml.includes('Corrected Library Notice') && /w:pStyle w:val="Title"/.test(wordDoc.xml),
)
check(
  'Word: opens with the simulated notice',
  wordDoc.xml.includes('Simulated OCR result (mock mode)'),
)
check('Word: list item is a Word bullet', /w:numPr/.test(wordDoc.xml))

// ── Searchable PDF from a PDF upload ────────────────────────────────────────
const pdf = await exportAs('Searchable PDF')
check(
  'PDF: downloaded with a simulated file name',
  /-ocr-simulated\.pdf$/.test(pdf?.name ?? ''),
  pdf?.name,
)
const pdfPages = pdf ? await pdfText(pdf.content) : []
check('PDF: keeps all 3 original pages', pdfPages.length === 3)
check('PDF: original page text kept', pdfPages[0]?.includes('Test page 1'))
check(
  'PDF: corrected OCR text searchable on page 1',
  pdfPages[0]?.includes('Corrected Library Notice'),
  pdfPages[0]?.slice(0, 160),
)
check(
  'PDF: every page marked as simulated',
  pdfPages.every((p) => p.includes('Simulated OCR text (mock mode)')),
)

// ── Searchable PDF from an image ────────────────────────────────────────────
await processScenario('table', { file: 'photo.png', goal: 'Editable copy' })
const fromImage = await exportAs('Searchable PDF')
const imagePages = fromImage ? await pdfText(fromImage.content) : []
check(
  'PDF from PNG: one page with the table text',
  imagePages.length === 1 && imagePages[0].includes('Notebook'),
  imagePages[0]?.slice(0, 120),
)

// ── Word with pictures (crops through the proxy) ────────────────────────────
await processScenario('pictures', { file: 'photo.png', goal: 'Accessible version' })
const withPictures = await exportAs('Word')
const picturesDoc = withPictures ? docx(withPictures) : { xml: '', media: [] }
check('Word: picture crops embedded', picturesDoc.media.length > 0, picturesDoc.media.join(','))
check('Word: picture descriptions included', /Description:/.test(picturesDoc.xml))

// ── Bahasa Melayu labels ────────────────────────────────────────────────────
await page.click('[role=group] button[lang=ms]')
await waitText('Eksport', 5000)
const malayItems = await menuItems()
check(
  'BM: format names translated',
  malayItems.some((i) => i.label === 'PDF boleh dicari (.pdf)'),
)
const malayWord = await exportAs('Word')
check(
  'BM: Word notice in Bahasa Melayu',
  malayWord ? docx(malayWord).xml.includes('Hasil OCR simulasi') : false,
  malayWord
    ? `${malayWord.name}: ${docx(malayWord)
        .xml.replace(/<[^>]+>/g, ' ')
        .replace(/\s+/g, ' ')
        .slice(0, 160)}`
    : 'no download',
)
await page.click('[role=group] button[lang=en]')
await wait(300)

// ── TIFF: PDF unavailable, with the reason ──────────────────────────────────
const tiff = s.file('scan.tiff')
// Little-endian header pointing at one (empty) image directory: one page for the server's page count.
fs.writeFileSync(
  tiff,
  Buffer.concat([Buffer.from([0x49, 0x49, 0x2a, 0x00, 0x08, 0x00, 0x00, 0x00]), Buffer.alloc(64)]),
)
await processScenario('standard', { file: 'scan.tiff' })
const tiffItems = await page.evaluate(async () => {
  document.querySelector('button[aria-haspopup=menu]').click()
  await new Promise((r) => setTimeout(r, 150))
  return [...document.querySelectorAll('[role=menuitem]')].map((b) => ({
    text: b.innerText,
    disabled: b.getAttribute('aria-disabled') === 'true',
  }))
})
const pdfItem = tiffItems.find((i) => i.text.startsWith('Searchable PDF'))
check(
  'TIFF: searchable PDF disabled with a reason',
  pdfItem?.disabled === true && pdfItem.text.includes('TIFF'),
  JSON.stringify(pdfItem),
)

await s.finish()
