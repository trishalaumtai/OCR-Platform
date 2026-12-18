/**
 * Word and searchable PDF exports, downloaded from the real app and opened to check their contents
 * (Word: the document XML and embedded images; PDF: text extracted with PDF.js). Run with `npm run e2e`.
 */
import { strFromU8, unzipSync } from 'fflate'
import fs from 'node:fs'
import { getDocument } from 'pdfjs-dist/legacy/build/pdf.mjs'
import { makeTiff, start, wait } from './lib.mjs'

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

// ── Word first for "Editable document" ─────────────────────────────────────
await processScenario('standard')
const items = await menuItems()
check(
  'menu offers Word and Searchable PDF first',
  items[0]?.label === 'Word (.docx)' && items[1]?.label === 'Searchable PDF (.pdf)',
  JSON.stringify(items.map((i) => i.label)),
)
check(
  'no "Recommended" badge in the menu (kept for a later version)',
  await page.evaluate(async () => {
    document.querySelector('button[aria-haspopup=menu]').click()
    await new Promise((r) => setTimeout(r, 150))
    const text = document.querySelector('[role=menu]')?.innerText ?? ''
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    return text.length > 0 && !/Recommended/i.test(text)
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
  'Word: named after the upload (no "-simulated" suffix)',
  word?.name === 'three-pages-ocr.docx',
  word?.name,
)
const wordDoc = word ? docx(word) : { xml: '', media: [] }
check(
  'Word: corrected title, as a Word title',
  wordDoc.xml.includes('Corrected Library Notice') && /w:pStyle w:val="Title"/.test(wordDoc.xml),
)
const firstWordText = /<w:t(?: [^>]*)?>([^<]*)<\/w:t>/.exec(wordDoc.xml)?.[1]
check(
  'Word: opens with the document itself (no simulated notice)',
  firstWordText === 'Corrected Library Notice' && !/Simulated|mock mode/i.test(wordDoc.xml),
  firstWordText,
)
check('Word: list item is a Word bullet', /w:pStyle w:val="ListBullet"/.test(wordDoc.xml))

// ── Searchable PDF from a PDF upload ────────────────────────────────────────
const pdf = await exportAs('Searchable PDF')
check(
  'PDF: named after the upload (no "-simulated" suffix)',
  pdf?.name === 'three-pages-ocr.pdf',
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
  'PDF: pages 2 and 3 keep their own text, no page has a watermark',
  pdfPages[1]?.includes('Test page 2') &&
    pdfPages[2]?.includes('Test page 3') &&
    pdfPages.every((p) => !/Simulated|mock mode/i.test(p)),
  pdfPages.map((p) => p.slice(0, 60)).join(' | '),
)

// ── Searchable PDF from an image ────────────────────────────────────────────
await processScenario('table', { file: 'photo.png' })
const fromImage = await exportAs('Searchable PDF')
const imagePages = fromImage ? await pdfText(fromImage.content) : []
check(
  'PDF from PNG: one page with the table text',
  imagePages.length === 1 && imagePages[0].includes('Notebook'),
  imagePages[0]?.slice(0, 120),
)

// ── Word with pictures (crops through the proxy) ────────────────────────────
await processScenario('pictures', { file: 'photo.png', describePictures: true })
const withPictures = await exportAs('Word')
const picturesDoc = withPictures ? docx(withPictures) : { xml: '', media: [] }
check('Word: picture crops embedded', picturesDoc.media.length > 0, picturesDoc.media.join(','))
check(
  'Word: picture descriptions included',
  /Image description \(generated\)/.test(picturesDoc.xml),
)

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
  'BM: Word picture labels in Bahasa Melayu',
  malayWord ? docx(malayWord).xml.includes('Huraian imej') : false,
  malayWord
    ? `${malayWord.name}: ${docx(malayWord)
        .xml.replace(/<[^>]+>/g, ' ')
        .replace(/\s+/g, ' ')
        .slice(0, 160)}`
    : 'no download',
)
await page.click('[role=group] button[lang=en]')
await wait(300)

// ── Repeated headers, footers and logos (finding 2.1) ──────────────────────
// One page: nothing can repeat, so no option. Several pages: on by default, and unticking it
// asks the server to keep them.
const repeatsOption = () =>
  page.evaluate(async () => {
    document.querySelector('button[aria-haspopup=menu]').click()
    await new Promise((r) => setTimeout(r, 150))
    const item = document.querySelector('[data-testid=export-repeats]')
    const state = item ? item.getAttribute('aria-checked') : null
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    return state
  })
await processScenario('standard')
check('repeats: no option for a one-page document', (await repeatsOption()) === null)
await wait(200)
await processScenario('multi_page')
check('repeats: left out by default on a multi-page document', (await repeatsOption()) === 'true')
await wait(200)
await page.evaluate(async () => {
  document.querySelector('button[aria-haspopup=menu]').click()
  await new Promise((r) => setTimeout(r, 150))
  document.querySelector('[data-testid=export-repeats]').click()
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
})
await wait(200)
const exportUrls = []
const onRequest = (r) => {
  if (r.url().includes('/export?')) exportUrls.push(r.url())
}
page.on('request', onRequest)
await exportAs('Plain text')
page.off('request', onRequest)
check(
  'repeats: unticked, the download asks to keep them (and the choice is remembered)',
  exportUrls.some((u) => u.includes('repeats=keep')) &&
    (await page.evaluate(() => localStorage.getItem('ocr.exportRepeats'))) === 'keep',
  exportUrls.join(' '),
)
await page.evaluate(() => localStorage.removeItem('ocr.exportRepeats'))

// ── TIFF: searchable PDF made on the server from the image ──────────────────
const tiff = s.file('scan.tiff')
// A real one-page TIFF: the server counts its pages and reads its image size.
fs.writeFileSync(tiff, makeTiff())
await processScenario('standard', { file: 'scan.tiff' })
const tiffItems = await menuItems()
check(
  'TIFF: searchable PDF offered',
  tiffItems.find((i) => i.label.startsWith('Searchable PDF'))?.disabled === false,
  JSON.stringify(tiffItems),
)
const fromTiff = await exportAs('Searchable PDF')
const tiffPages = fromTiff ? await pdfText(fromTiff.content) : []
check(
  'TIFF: PDF named after the upload, one page with the OCR text',
  fromTiff?.name === 'scan-ocr.pdf' && tiffPages.length === 1 && tiffPages[0].trim().length > 0,
  `${fromTiff?.name} ${tiffPages.length} ${tiffPages[0]?.slice(0, 60)}`,
)

await s.finish()
