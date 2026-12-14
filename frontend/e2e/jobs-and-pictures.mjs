/**
 * Long documents as background jobs (queued → running → done, cancel) and picture crops through
 * the backend proxy. Run with `npm run e2e`. Uploads files named for the fake OCR service's
 * "long_document" and "pictures" results (e.g. long_document-twelve-pages.pdf).
 */
import path from 'node:path'
import { apiFetch, BASE, start, wait } from './lib.mjs'

const s = await start('jobs-and-pictures')
const { page, check, text, waitText, clickByText, upload, out } = s
const longDocument = s.scenarioFile('long_document', 'twelve-pages.pdf')
const shot = (name) => page.screenshot({ path: path.join(out, name) })

const requests = []
page.on('request', (r) => requests.push(`${r.method()} ${new URL(r.url()).pathname}`))
const responses = []
page.on('response', (r) => responses.push(`${r.status()} ${new URL(r.url()).pathname}`))

// ── Long document: queued → running → done ──────────────────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await page.evaluate(() => localStorage.clear())
await page.reload({ waitUntil: 'networkidle0' })
await upload(longDocument)
await s.waitProcessEnabled()
await clickByText('button', 'Process document')
check('job: queued message', await waitText('Waiting for its turn', 4000))
await shot('job-queued.png')
check('job: running message', await waitText('Reading the pages in the background', 6000))
check('job: cancel still offered while running', (await text()).includes('Cancel'))
const reviewed = await page
  .waitForFunction(() => location.pathname.startsWith('/review/'), { timeout: 15000 })
  .then(() => true)
  .catch(() => false)
check('job: result opens when done', reviewed)
await wait(800)
check(
  'job: first POST answered 202',
  responses.some((r) => r.startsWith('202 /api/ocr/process')),
)
check(
  'job: polled the job endpoint',
  responses.filter((r) => /\/api\/ocr\/jobs\//.test(r)).length >= 2,
)
check(
  'job: final poll answered 200',
  responses.some((r) => /^200 \/api\/ocr\/jobs\//.test(r)),
)
let t = await text()
check(
  'job: 12-page result shown',
  t.includes('Community Library Handbook') &&
    (await page.$$('nav[aria-label="Result pages"] li')).length === 12,
)
check(
  'job: result names the uploaded file, with no "simulated" label',
  t.includes(longDocument) && !/Simulated/i.test(t),
)
await shot('job-done.png')

// ── Cancel stops polling and keeps the user on the upload page ─────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await upload(longDocument)
await s.waitProcessEnabled()
await clickByText('button', 'Process document')
await waitText('processed in the background', 4000)
await clickByText('button', 'Cancel')
const pollsAtCancel = requests.filter((r) => r.startsWith('GET /api/ocr/jobs/')).length
await wait(3500)
check(
  'cancel: back to ready, no result',
  (await page.evaluate(() => location.pathname)) === '/upload' &&
    (await text()).includes('Process document'),
)
check(
  'cancel: polling stops',
  requests.filter((r) => r.startsWith('GET /api/ocr/jobs/')).length === pollsAtCancel,
)

// Cancel only stops waiting: the service keeps reading, and the pages are already counted. Pressing
// Process again with the same file and settings picks that job up instead of paying twice.
const usage = async () => (await (await apiFetch('/account/usage')).json()).pages_used
const usedAfterCancel = await usage()
await s.waitProcessEnabled()
await clickByText('button', 'Process document')
const reattached = await page
  .waitForFunction(() => location.pathname.startsWith('/review/'), { timeout: 15000 })
  .then(() => true)
  .catch(() => false)
check(
  'cancel then Process again: same job, no second charge',
  reattached && (await usage()) === usedAfterCancel,
  `pages used ${usedAfterCancel} -> ${await usage()}`,
)

// ── Job messages in Bahasa Melayu ───────────────────────────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await upload(longDocument) // chosen again: a new submission
await page.click('[role=group] button[lang=ms]')
await waitText('Proses dokumen', 5000)
await page.evaluate(() => document.querySelector('button.w-full[class*="from-brand-300"]')?.click())
check('job: queued message in BM', await waitText('Menunggu giliran', 4000))
await page
  .waitForFunction(() => location.pathname.startsWith('/review/'), { timeout: 15000 })
  .catch(() => null)
await page.click('[role=group] button[lang=en]')
await wait(300)

// ── Unknown job id ──────────────────────────────────────────────────────────
const missing = await apiFetch('/ocr/jobs/not-a-real-job')
check(
  'unknown job: 404 job_not_found',
  missing.status === 404 && (await missing.json()).error.code === 'job_not_found',
)

// ── Pictures through the proxy ──────────────────────────────────────────────
await s.processScenario('pictures', { file: 'photo.png', goal: 'Screen-reader friendly' })
await wait(800)
const images = await page.$$eval('img[src*="/ocr/media/"]', (imgs) =>
  imgs.map((img) => ({
    src: img.getAttribute('src'),
    alt: img.alt,
    loaded: img.complete && img.naturalWidth > 0,
  })),
)
check(
  'pictures: crops shown through the proxy',
  images.length > 0 && images.every((i) => i.loaded),
  JSON.stringify(images.slice(0, 2)),
)
check(
  'pictures: image alt text is the description',
  images.every((i) => i.alt.length > 3),
)
check(
  'pictures: browser never asks the OCR service directly',
  !requests.some((r) => r.includes(' /media/')),
)
await shot('pictures.png')

await s.processScenario('pictures', { file: 'photo.png', goal: 'Just the text' })
await page.click('#result-tab-document').catch(() => null)
await wait(500)
check(
  'pictures: no crops when the goal does not keep them',
  (await page.$$('img[src*="/ocr/media/"]')).length === 0,
)

await s.finish()
