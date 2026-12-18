/**
 * Core workflow in English: upload → OCR (the fake OCR service) → review → correct → export →
 * failure and retry, every OCR result scenario, and the phone layout. Run with `npm run e2e`
 * (see e2e/lib.mjs). The scenario comes from the uploaded file's name (e.g. "table-photo.png").
 */
import fs from 'node:fs'
import path from 'node:path'
import { api, BASE, start, wait } from './lib.mjs'

const s = await start('workflow')
const { page, check, text, waitText, clickByText, setValue, scenarioFile, upload } = s
const { processScenario, exportAs, menuItems, downloads, out } = s
const shot = (name) => page.screenshot({ path: path.join(out, name) })
const asText = (file) => file?.content.toString('utf8') ?? ''

let dialogMode = 'accept'
const dialogs = []
page.on('dialog', async (dialog) => {
  if (dialog.type() === 'beforeunload') return // accepted by lib.mjs
  dialogs.push(dialog.message())
  await (dialogMode === 'accept' ? dialog.accept() : dialog.dismiss())
})
const chip = (label) =>
  page.evaluate(
    (l) => [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === l)?.click(),
    label,
  )
async function editFirst(value) {
  const button = await page.$('button[aria-label^="Correct this"]')
  if (!button) return false
  await button.click()
  await page.waitForSelector('textarea', { timeout: 3000 })
  await setValue('textarea', value)
  await clickByText('button', 'Save correction')
  await wait(200)
  return true
}

// Fresh browser storage: English is the default.
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await page.evaluate(() => localStorage.clear())

// ── Open the platform ───────────────────────────────────────────────────────
await page.goto(`${BASE}/`, { waitUntil: 'networkidle0' })
await waitText('Backend connected')
let t = await text()
check('open: backend connected shown', t.includes('Backend connected'))
const health = await api('/health')
check(
  'open: health reports the OCR service ready, without a mock mode',
  health.ocr_service === 'ready' && !('ocr_mode' in health),
  JSON.stringify(health),
)
check(
  'open: no "OCR service unavailable" badge while the service is up',
  !/OCR service (unavailable|partly unavailable)/.test(t) && !/Mock mode/.test(t),
)

// ── Upload, preview, goal, process (multi-page) ─────────────────────────────
check('multi-page: processed and review opened', await processScenario('multi_page'))
t = await text()
check(
  'review: opens with the result views, with no "simulated" label',
  Boolean(await page.$('[role=tab]')) && !/Simulated/i.test(t),
)
check('review: export button present', Boolean(await page.$('button[aria-haspopup=menu]')))
await shot('01-review.png')

await clickByText('[role=tab]', 'Document')
await wait(200)
check(
  'review: the 3-page result from the OCR service',
  (await page.$$('nav[aria-label="Result pages"] li')).length === 3,
)
await chip('2')
await wait(400)
check('pages: navigate to page 2', (await page.$('[aria-label="Result for page 2"]')) !== null)
await chip('1')
await wait(300)

// ── Correct OCR text ────────────────────────────────────────────────────────
t = await text()
check('edit: hint shown', t.includes('Spotted a mistake?'))
const firstOriginal = await page.evaluate(
  () => document.querySelector('[data-element-index="0"]')?.innerText.split('\n')[0],
)
check('edit: pencil opens editor and saves', await editFirst('CORRECTED TITLE E2E'))
t = await text()
check('edit: corrected text shown', t.includes('CORRECTED TITLE E2E'))
check('edit: marked "Corrected by you"', t.includes('Corrected by you'))
check('edit: corrections banner', /You have made 1 correction/.test(t))
await clickByText('summary', 'Show original OCR text')
await wait(150)
check(
  'edit: original still available',
  Boolean(firstOriginal) && (await text()).includes(firstOriginal),
)
await chip('2')
await wait(300)
check('edit: no editor carried to page 2', (await page.$('textarea')) === null)
await chip('1')
await wait(300)
check('edit: survives page change', (await text()).includes('CORRECTED TITLE E2E'))
await (await page.$$('button[aria-label^="Correct this"]'))[1]?.click()
await page.waitForSelector('textarea').catch(() => null)
await setValue('textarea', 'SHOULD NOT APPEAR')
await page.keyboard.press('Escape')
await wait(200)
check(
  'edit: Escape cancels',
  !(await text()).includes('SHOULD NOT APPEAR') && (await page.$('textarea')) === null,
)
await clickByText('[role=tab]', 'Text')
await wait(200)
t = await text()
check(
  'text view: uses corrected text',
  t.includes('CORRECTED TITLE E2E') && t.includes('Includes your 1 correction'),
)
await shot('02-edited.png')

// ── Export ──────────────────────────────────────────────────────────────────
const txt = await exportAs('Plain text')
check('export txt: downloaded', Boolean(txt), txt?.name)
check(
  'export txt: named after the upload, without "-simulated"',
  txt?.name === 'multi_page-three-pages-ocr.txt',
  txt?.name,
)
check('export txt: corrected text', asText(txt).includes('CORRECTED TITLE E2E'))
const json = await exportAs('Full data')
let parsed = null
try {
  parsed = JSON.parse(asText(json))
} catch {
  parsed = null
}
check('export json: valid JSON', Boolean(parsed), json?.name)
check(
  'export json: names the upload, 1 correction with original, no "simulated" flag',
  parsed?.document === 'multi_page-three-pages.pdf' &&
    parsed?.corrected === true &&
    !('simulated' in (parsed ?? {})) &&
    parsed?.corrections?.length === 1 &&
    parsed.corrections[0].original === firstOriginal,
)
check(
  'export json: result has corrected text',
  JSON.stringify(parsed?.result ?? {}).includes('CORRECTED TITLE E2E'),
)
const md = await exportAs('Markdown')
check('export md: downloaded with heading', Boolean(md) && /^#{1,2} /m.test(asText(md)), md?.name)
const items = await menuItems()
check(
  'export: CSV disabled when no tables',
  items.find((i) => i.label.startsWith('CSV'))?.disabled === true,
)
check('export: menu closes with Escape', (await page.$('[role=menu]')) === null)

await clickByText('[role=tab]', 'Document')
await wait(200)
await clickByText('button', 'Undo correction')
await wait(200)
t = await text()
check(
  'edit: undo restores original',
  !t.includes('CORRECTED TITLE E2E') && !t.includes('You have made'),
)

// ── Corrections are saved with the document, so processing again loses nothing ──
await editFirst('KEEP ME')
check('save: corrections saved to the server', await s.waitCorrectionsSaved(4000))
const dialogCount = dialogs.length
await clickByText('button', 'Back to upload')
await page
  .waitForFunction(() => location.pathname === '/upload', { timeout: 5000 })
  .catch(() => null)
await wait(500)
t = await text()
check(
  'back: a fresh upload page (no file left to replace or process again)',
  t.includes('Browse files') && !t.includes('Process again') && !t.includes('Replace'),
)
check('back: no "unsaved corrections" question once they are saved', dialogs.length === dialogCount)
await clickByText('a', 'My documents')
check('back: the document is kept in My documents', await waitText('Open', 5000))

// ── Another file: tables ────────────────────────────────────────────────────
check('table: processed', await processScenario('table', { file: 'photo.png' }))
await clickByText('[role=tab]', 'Tables')
await wait(300)
t = await text()
check('table: Tables view shows the table', /Table 1/.test(t) && t.includes('Download CSV'))
const csvItems = await menuItems()
check(
  'table: CSV export enabled',
  csvItems.some((i) => i.label.startsWith('CSV') && !i.disabled),
)
await clickByText('[role=tab]', 'Document')
await wait(200)
await (await page.$('button[aria-label="Correct this table"]'))?.click()
await page
  .waitForSelector('input[aria-label="Row 2, column 1"]', { timeout: 3000 })
  .catch(() => null)
check(
  'table edit: cell grid editor',
  (await page.$('input[aria-label="Row 2, column 1"]')) !== null,
)
await setValue('input[aria-label="Row 2, column 1"]', 'Notebook, A4 "lined"')
await clickByText('button', 'Save correction')
await wait(300)
check('table edit: grid shows corrected cell', (await text()).includes('Notebook, A4 "lined"'))
const csv = await exportAs('CSV')
check('export csv: downloaded', Boolean(csv), csv?.name)
check('export csv: corrected + quoted cell', asText(csv).includes('"Notebook, A4 ""lined"""'))
check('export csv: UTF-8 BOM for Excel', asText(csv).charCodeAt(0) === 0xfeff)
await clickByText('[role=tab]', 'Tables')
await wait(200)
const before = new Set(fs.readdirSync(downloads))
await clickByText('button', 'Download CSV')
await wait(800)
const perTable = fs.readdirSync(downloads).filter((f) => !before.has(f))
check(
  'tables view: per-table CSV',
  perTable.some((f) => /-table-1\.csv$/.test(f)),
  perTable.join(','),
)
await shot('03-table.png')

// ── A statement whose total does not add up (finding 1.2 / 1.3) ─────────────
// The made-up "Total comprehensive income" row repeats the Net profit figure in Total equity.
check('sums: processed', await processScenario('statement', { file: 'photo.png' }))
await page.waitForSelector('[data-testid=sum-check]', { timeout: 5000 }).catch(() => null)
t = await text()
const badge = () =>
  page.$eval('[data-testid=quality-badge]', (b) => b.textContent?.trim()).catch(() => '')
check('sums: page asks for a check', (await badge()) === 'Please check', await badge())
check('sums: the reason is given', t.includes('A total in a table does not add up.'))
check(
  'sums: the wrong total is highlighted',
  (await page.$$eval('td[data-flagged]', (cells) => cells.map((c) => c.textContent))).some((c) =>
    c.includes('60,250'),
  ),
)
check('sums: note under the table', (await text()).includes('This total does not add up.'))
// Finding 3.6: copying a page header gives its text, not "PAGE HEADERLAPORAN ...".
const copied = await page.evaluate(() => {
  const block = [...document.querySelectorAll('p')].find((p) =>
    p.textContent?.includes('LAPORAN SUKU TAHUN 8'),
  )
  if (!block) return null
  getSelection()?.selectAllChildren(block)
  const text = getSelection()?.toString() ?? ''
  getSelection()?.removeAllRanges()
  return text
})
check(
  'copy: page header label left out of copied text',
  copied?.trim() === 'LAPORAN SUKU TAHUN 8',
  copied,
)
await (await page.$('button[aria-label="Correct this table"]'))?.click()
await page
  .waitForSelector('input[aria-label="Row 5, column 5"]', { timeout: 3000 })
  .catch(() => null)
await setValue('input[aria-label="Row 5, column 5"]', '59,050')
await clickByText('button', 'Save correction')
// Flags left on the current table (the OCR's original, under "Show original", keeps its own).
const currentFlags = () =>
  page.$$eval(
    'td[data-flagged], [data-testid=sum-check]',
    (nodes) => nodes.filter((n) => !n.closest('details')).length,
  )
await page
  .waitForFunction(
    () =>
      [...document.querySelectorAll('[data-testid=sum-check]')].every((n) => n.closest('details')),
    { timeout: 3000 },
  )
  .catch(() => null)
check(
  'sums: corrected total clears the check',
  (await badge()) === 'Looks good' && (await currentFlags()) === 0,
  `${await badge()}, ${await currentFlags()} flags`,
)
check(
  'sums: the original under "Show original" still shows the wrong total',
  (await page.$$eval('details td[data-flagged]', (cells) => cells.length)) > 0,
)

// ── OCR service failure, Try again, then another file ───────────────────────
// "fail-small.png" makes the fake OCR service answer HTTP 502, every time.
const processPosts = []
const countPosts = (r) => {
  if (r.method() === 'POST' && new URL(r.url()).pathname === '/api/ocr/process')
    processPosts.push(1)
}
page.on('request', countPosts)
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await upload(scenarioFile('failure', 'small.png'))
await clickByText('button', 'Process document')
check(
  'failure: the OCR service failure is shown',
  (await waitText("We couldn't process this document")) &&
    (await text()).includes('The OCR service failed'),
)
check('failure: stays on upload', await page.evaluate(() => location.pathname === '/upload'))
const postsBeforeRetry = processPosts.length
const retried = await clickByText('button', 'Try again')
await wait(300)
check(
  'failure: Try again sends the document again (and it fails again)',
  retried &&
    processPosts.length === postsBeforeRetry + 1 &&
    (await waitText("We couldn't process this document")) &&
    (await page.evaluate(() => location.pathname === '/upload')),
  `${postsBeforeRetry} -> ${processPosts.length} requests`,
)
page.off('request', countPosts)
await upload('small.png')
await clickByText('button', 'Process document')
const reviewed = await page
  .waitForFunction(() => location.pathname.startsWith('/review/'), { timeout: 10000 })
  .then(() => true)
  .catch(() => false)
check('failure: another file then processes normally', reviewed)

// ── Unsupported / empty file ────────────────────────────────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await upload('notes.docx')
check('unsupported file rejected', await waitText('not supported', 3000))
await upload('empty.png')
check('empty file rejected', await waitText('empty', 3000))

// ── Other scenarios ─────────────────────────────────────────────────────────
await processScenario('formula')
check('formula: readable formula shown', (await text()).includes('Show formula source'))
await (await page.$('button[aria-label="Correct this formula"]'))?.click()
check('formula: editor labelled as LaTeX source', await waitText('Formula source (LaTeX)', 2000))
await page.keyboard.press('Escape')

await processScenario('pictures', { describePictures: true })
check('pictures: description shown', (await text()).includes('Description:'))
check(
  'pictures: no pencil on pictures',
  (await page.$('button[aria-label="Correct this image"]')) === null,
)

await processScenario('quality_warnings')
check('warnings: "Please check" summary', (await text()).includes('Please check'))

await processScenario('empty')
t = await text()
const emptyItems = await menuItems()
check('empty: page message shown', /Nothing was found on this page|no data/.test(t))
// The "empty" scenario is empty + partial: page 1 is empty, page 2 still has some text.
check(
  'empty/partial: TXT enabled, CSV disabled, JSON enabled',
  emptyItems.find((i) => i.label.startsWith('Plain'))?.disabled === false &&
    emptyItems.find((i) => i.label.startsWith('CSV'))?.disabled === true &&
    emptyItems.find((i) => i.label.startsWith('Full'))?.disabled === false,
)

await processScenario('standard')
check(
  'no technical details option on the review page',
  !(await text()).includes('Technical details'),
)

// ── Phone (set before processing: puppeteer reloads on isMobile, which clears the session) ──
await page.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true })
await processScenario('standard')
await wait(500)
check(
  'mobile: no horizontal overflow',
  await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
)
const pencilOpacity = await page.evaluate(() => {
  const button = document.querySelector('button[aria-label^="Correct this"]')
  return button ? getComputedStyle(button).opacity : null
})
check('mobile: pencil visible on touch', pencilOpacity === '1', `opacity=${pencilOpacity}`)
await page.click('button[aria-haspopup=menu]')
await wait(200)
check(
  'mobile: export menu inside viewport',
  await page.evaluate(() => {
    const menu = document.querySelector('[role=menu]')?.getBoundingClientRect()
    return Boolean(menu) && menu.left >= 0 && menu.right <= innerWidth
  }),
)
await shot('04-mobile.png')

// The failure scenario answers HTTP 502 on purpose; Chrome logs every non-2xx response.
await s.finish({ ignoreConsole: [/status of 502/] })
