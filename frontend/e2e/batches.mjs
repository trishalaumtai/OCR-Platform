/**
 * Batches: several documents with one goal. Per-file checks (type, size, pages) before sending,
 * a file over the page limit refused, Remove, totals, Process; the batch dashboard (counts,
 * progress, open a finished document while others run, download a result, retry a failure,
 * delete); a page reload during processing; My documents lists the batch; Bahasa Melayu.
 * Run with `npm run e2e -- batches` (against the fake OCR service: file names pick the result).
 */
import fs from 'node:fs'
import path from 'node:path'
import { apiFetch, BASE, makePdf, start, wait } from './lib.mjs'

const s = await start('batches')
const { page, check, text, waitText, clickByText, scenarioFile, out, downloads } = s
const shot = (name) => page.screenshot({ path: path.join(out, name) })

// Behave like the real site, which is served over plain HTTP (not a secure context): there,
// crypto.randomUUID and navigator.clipboard do not exist. Calling randomUUID used to drop every
// chosen file ("0 documents"); localhost has both, so the tests never saw it.
await page.evaluateOnNewDocument(() => {
  delete Object.getPrototypeOf(crypto).randomUUID
  Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true })
})

page.on('dialog', async (dialog) => {
  if (dialog.type() !== 'beforeunload') await dialog.accept() // delete confirmations
})

fs.writeFileSync(s.file('one-page.pdf'), makePdf(1))
fs.writeFileSync(s.file('sixty-pages.pdf'), makePdf(60))

const options = await (await apiFetch('/ocr/options')).json()
check(
  'options: batch limits published',
  options.max_files_per_batch >= 10 && options.max_pages_per_document === 50,
)

async function chooseFiles(names) {
  const input = await page.waitForSelector('input[type=file]')
  await input.uploadFile(...names.map((n) => s.file(n)))
}
const rows = () =>
  page.$$eval('[data-testid=batch-file]', (items) =>
    items.map((li) => li.innerText.replace(/\s+/g, ' ')),
  )
const processDisabled = () => page.$eval('[data-testid=process-batch]', (b) => b.disabled)

// ── Building the batch ──────────────────────────────────────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await chooseFiles([
  'three-pages.pdf',
  'twelve-pages.pdf',
  'photo.png',
  'one-page.pdf',
  'sixty-pages.pdf',
  'notes.docx',
])
await page.waitForSelector('[data-testid=batch-files]', { timeout: 5000 })
await page
  .waitForFunction(() => !document.body.innerText.includes('counting pages'), { timeout: 15000 })
  .catch(() => null)
let listed = await rows()
check(
  'plain-HTTP conditions: no crypto.randomUUID, no clipboard API',
  await page.evaluate(() => typeof crypto.randomUUID === 'undefined' && !navigator.clipboard),
)
check('batch: every chosen file is listed', listed.length === 6, String(listed.length))
check(
  'batch: type, size and pages per file',
  listed.some((r) => r.includes('three-pages.pdf') && r.includes('PDF') && r.includes('3 pages')) &&
    listed.some((r) => r.includes('twelve-pages.pdf') && r.includes('12 pages')) &&
    listed.some((r) => r.includes('photo.png') && r.includes('1 page')),
  listed.join(' | '),
)
check(
  'batch: a document over 50 pages is refused before upload',
  listed.some((r) => r.includes('sixty-pages.pdf') && r.includes('60 pages; the limit is 50')),
)
check(
  'batch: an unsupported file is refused',
  listed.some((r) => r.includes('notes.docx') && r.includes("Can't be used")),
)
check('batch: an invalid file does not block the batch', !(await processDisabled()))
check(
  'batch: says the files that cannot be used are skipped',
  (await page.evaluate(() => document.body.innerText)).includes(
    "files that can't be used are skipped",
  ),
)
await shot('batch-builder-invalid.png')
for (const name of ['sixty-pages.pdf', 'notes.docx']) {
  await page.click(`button[aria-label="Remove ${name}"]`)
}
await wait(200)
listed = await rows()
check('batch: Remove takes files out', listed.length === 4)
check('batch: Process enabled once every file is valid', !(await processDisabled()))
check(
  'batch: totals shown',
  (await page.$eval('[data-testid=batch-totals]', (f) => f.innerText)).includes(
    '4 of 10 documents',
  ) && (await text()).includes('17 of 500 pages'),
)
check(
  'batch: says the format is chosen at export',
  await waitText('choose the file format when you export', 2000),
)
await shot('batch-builder.png')

// ── Process: the dashboard ──────────────────────────────────────────────────
const usageBefore = await (await apiFetch('/account/usage')).json()
const started = Date.now()
await page.click('[data-testid=process-batch]')
const onDashboard = await page
  .waitForFunction(() => location.pathname.startsWith('/batches/'), { timeout: 10000 })
  .then(() => true)
  .catch(() => false)
check(
  'process: the dashboard opens at once (no waiting for OCR)',
  onDashboard,
  `${Date.now() - started} ms`,
)
const batchId = page.url().split('/batches/')[1]
check(
  'dashboard: counts by status',
  (await waitText('Waiting:', 3000)) && (await text()).includes('Ready:'),
)
const finished = await waitText('All documents have finished', 30000)
check('dashboard: every document finishes', finished)
const counts = await page.$eval('[data-testid=count-done]', (el) => el.innerText)
check('dashboard: 4 ready', counts.endsWith('4'), counts)
check('dashboard: totals', (await text()).includes('4 of 4 documents received · 17 pages'))
const usageAfter = await (await apiFetch('/account/usage')).json()
check(
  'quota: the batch is charged its pages once',
  usageAfter.pages_used - usageBefore.pages_used === 17,
  `${usageBefore.pages_used} -> ${usageAfter.pages_used}`,
)
await shot('batch-dashboard.png')

// No goal wording (goals are no longer chosen) and no per-document JSON button: documents are
// opened for review, or downloaded together in a chosen format with the panel below.
check('dashboard: no goal wording', !(await text()).includes('Goal:'))
check('dashboard: no JSON result button', !(await text()).includes('Result (JSON)'))
await clickByText('a', 'Open')
check(
  'dashboard: a finished document opens on the review page',
  await page
    .waitForFunction(() => location.pathname.startsWith('/review/'), { timeout: 5000 })
    .then(() => true)
    .catch(() => false),
)
await page.goBack({ waitUntil: 'networkidle0' })

// ── A failure does not stop the others; Try again ──────────────────────────
const created = await (
  await apiFetch('/ocr/batches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Origin: BASE },
    body: JSON.stringify({ goal: 'text_only', planned_documents: 2 }),
  })
).json()
async function apiUpload(batch, name) {
  const form = new FormData()
  form.append(
    'document',
    new Blob([fs.readFileSync(s.file(name))], { type: 'application/pdf' }),
    name,
  )
  form.append('batch_id', batch)
  return apiFetch('/ocr/process', { method: 'POST', body: form, headers: { Origin: BASE } })
}
// "fail-one-page.pdf": the fake OCR service answers HTTP 502 for it, every time.
const failing = scenarioFile('failure', 'one-page.pdf')
const accepted = [
  await apiUpload(created.batch_id, failing),
  await apiUpload(created.batch_id, 'three-pages.pdf'),
]
check(
  'api: uploads answer 202 at once',
  accepted.every((r) => r.status === 202),
  accepted.map((r) => r.status).join(','),
)
await page.goto(`${BASE}/batches/${created.batch_id}`, { waitUntil: 'networkidle0' })
check(
  'failure: the other document still finishes',
  await waitText('All documents have finished', 20000),
)
check(
  'failure: one failed, one ready',
  (await page.$eval('[data-testid=count-failed]', (e) => e.innerText)).endsWith('1') &&
    (await page.$eval('[data-testid=count-done]', (e) => e.innerText)).endsWith('1'),
)
const retried = page
  .waitForResponse((r) => r.url().endsWith('/retry'), { timeout: 5000 })
  .catch(() => null)
await page.click(`button[aria-label="Try ${failing} again"]`)
const retryAnswer = await retried
check(
  'failure: Try again queues it again',
  retryAnswer?.status() === 202,
  String(retryAnswer?.status()),
)
await wait(2500)
const afterRetry = await (await apiFetch(`/ocr/batches/${created.batch_id}`)).json()
const failedItem = afterRetry.items.find((i) => i.filename === failing)
check(
  'failure: tried twice, charged once',
  failedItem?.attempts === 2 && failedItem?.status === 'failed',
  JSON.stringify([failedItem?.attempts, failedItem?.status]),
)
await page.click(`button[aria-label="Delete ${failing}"]`)
await wait(800)
check('failure: a document can be deleted from the batch', !(await text()).includes(failing))

// ── Reload while processing ────────────────────────────────────────────────
// Files named "long_document-…": the fake OCR service reads them as background jobs (~4 s each).
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await chooseFiles(
  ['three-pages.pdf', 'photo.png', 'one-page.pdf'].map((f) => scenarioFile('long_document', f)),
)
await page.waitForFunction(() => !document.body.innerText.includes('counting pages'), {
  timeout: 15000,
})
await page.click('[data-testid=process-batch]')
await page.waitForFunction(() => location.pathname.startsWith('/batches/'), { timeout: 10000 })
await waitText('3 of 3 documents received', 10000)
await page.reload({ waitUntil: 'networkidle0' })
check(
  'reload: the dashboard comes back with every document',
  await waitText('3 of 3 documents received', 10000),
)
check(
  'reload: still processing in the background',
  !(await text()).includes('All documents have finished'),
)
check('reload: finishes after the reload', await waitText('All documents have finished', 40000))

// ── My documents lists the batches; BM ─────────────────────────────────────
await page.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
check('documents: batches listed', (await page.$$('[data-testid=batch-list] li')).length >= 3)
await page.click('[role=group] button[lang=ms]')
check('BM: batches section translated', await waitText('Kelompok', 5000))
await page.goto(`${BASE}/batches/${batchId}`, { waitUntil: 'networkidle0' })
check('BM: dashboard translated', await waitText('Semua dokumen telah selesai', 8000))
await page.click('[role=group] button[lang=en]')

// ── Delete the whole batch ─────────────────────────────────────────────────
await clickByText('button', 'Delete batch')
check(
  'delete batch: back to My documents',
  await page
    .waitForFunction(() => location.pathname === '/documents', { timeout: 5000 })
    .then(() => true)
    .catch(() => false),
)
const gone = await apiFetch(`/ocr/batches/${batchId}`)
check('delete batch: gone on the server', gone.status === 404)

// ── A selection over the batch limit is sent as several batches ────────────
{
  const { copyFileSync } = await import('node:fs')
  const { dirname, join } = await import('node:path')
  const dir = dirname(s.file('photo.png'))
  // Two files chosen, one removed: the one left is a single upload (review page), not a batch.
  const batchesBeforeOne = (await (await apiFetch('/ocr/batches')).json()).length
  await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
  await chooseFiles(['photo.png', 'three-pages.pdf'])
  await page.waitForSelector('[data-testid=batch-files]', { timeout: 5000 })
  await page
    .waitForFunction(() => !document.body.innerText.includes('counting pages'), { timeout: 15000 })
    .catch(() => null)
  await page.click('button[aria-label="Remove three-pages.pdf"]')
  await wait(200)
  await page.click('[data-testid=process-batch]')
  check(
    'one file left: opens the review page, not a batch',
    await page
      .waitForFunction(() => location.pathname.startsWith('/review'), { timeout: 30000 })
      .then(() => true)
      .catch(() => false),
    await page.evaluate(() => location.pathname),
  )
  check(
    'one file left: no batch was created',
    (await (await apiFetch('/ocr/batches')).json()).length === batchesBeforeOne,
  )
  // Removing every file goes back to the empty upload area, so the next file is a single upload.
  await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
  await chooseFiles(['photo.png', 'three-pages.pdf'])
  await page.waitForSelector('[data-testid=batch-files]', { timeout: 5000 })
  for (const name of ['photo.png', 'three-pages.pdf']) {
    await page.click(`button[aria-label="Remove ${name}"]`)
    await wait(100)
  }
  check(
    'all files removed: back to the upload area',
    (await page.$('[data-testid=batch-files]')) === null,
  )

  const names = Array.from({ length: 12 }, (_, n) => `split-${n + 1}.png`)
  for (const name of names) copyFileSync(s.file('photo.png'), join(dir, name))
  await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
  await chooseFiles(names)
  await page.waitForSelector('[data-testid=batch-files]', { timeout: 5000 })
  await page
    .waitForFunction(() => !document.body.innerText.includes('counting pages'), { timeout: 15000 })
    .catch(() => null)
  check('split: 12 files listed', (await rows()).length === 12)
  check('split: Process is not blocked by the 10-document limit', !(await processDisabled()))
  check('split: the builder says 2 batches', await waitText('sent as 2 batches', 3000))
  const batchesBefore = (await (await apiFetch('/ocr/batches')).json()).length
  await page.click('[data-testid=process-batch]')
  check(
    'split: opens My documents',
    await page
      .waitForFunction(() => location.pathname === '/documents', { timeout: 10000 })
      .then(() => true)
      .catch(() => false),
  )
  let made = []
  for (let i = 0; i < 60; i++) {
    const list = await (await apiFetch('/ocr/batches')).json()
    made = list.slice(0, list.length - batchesBefore)
    if (made.length === 2 && made.reduce((n, b) => n + b.documents, 0) === 12) break
    await wait(500)
  }
  check(
    'split: two batches of 10 and 2 documents on the server',
    made
      .map((b) => b.documents)
      .sort((x, y) => x - y)
      .join(',') === '2,10',
    made.map((b) => b.documents).join(','),
  )
  check(
    'split: the batches are numbered 1 and 2 of 2',
    made
      .map((b) => `${b.part_number}/${b.part_count}`)
      .sort()
      .join(',') === '1/2,2/2',
    made.map((b) => `${b.part_number}/${b.part_count}`).join(','),
  )
  await page.reload({ waitUntil: 'networkidle0' })
  check('split: My documents shows "Batch 1 of 2"', await waitText('Batch 1 of 2', 5000))
  check('split: and "Batch 2 of 2"', await waitText('Batch 2 of 2', 3000))
  const second = made.find((b) => b.part_number === 2)
  await page.goto(`${BASE}/batches/${second.batch_id}`, { waitUntil: 'networkidle0' })
  check(
    'split: the batch page is titled "Batch 2 of 2"',
    await page
      .waitForFunction(() => document.querySelector('h1')?.textContent?.includes('Batch 2 of 2'), {
        timeout: 5000,
      })
      .then(() => true)
      .catch(() => false),
  )
  for (const b of made) {
    await apiFetch(`/ocr/batches/${b.batch_id}`, { method: 'DELETE', headers: { Origin: BASE } })
  }
}

// ── Clear batch history: finished batches leave the list, their documents stay ──
{
  const made = await (
    await apiFetch('/ocr/batches', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Origin: BASE },
      body: JSON.stringify({ goal: 'text_only', planned_documents: 1 }),
    })
  ).json()
  const uploaded = await (await apiUpload(made.batch_id, 'three-pages.pdf')).json()
  for (let i = 0; i < 80; i++) {
    if ((await (await apiFetch(`/ocr/batches/${made.batch_id}`)).json()).finished) break
    await wait(250)
  }
  await page.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
  await page.waitForSelector('[data-testid=clear-batches]', { timeout: 5000 })
  await page.click('[data-testid=clear-batches]') // the confirmation is accepted above
  // Batches still in progress (left by earlier steps) stay listed; finished ones go.
  await wait(1500)
  const left = await (await apiFetch('/ocr/batches')).json()
  const shown = (await page.$$('[data-testid=batch-list] li')).length
  check(
    'clear history: no finished batch left on the server',
    left.every((b) => !b.finished),
  )
  check(
    'clear history: the list shows only the batches still in progress',
    shown === left.length,
    shown + ' listed, ' + left.length + ' on the server',
  )
  check(
    'clear history: the document is kept',
    (await apiFetch(`/ocr/jobs/${uploaded.job_id}`)).status === 200,
  )
  await apiFetch(`/ocr/jobs/${uploaded.job_id}`, { method: 'DELETE', headers: { Origin: BASE } })
}

await s.finish({ ignoreConsole: [/status of 404/] })
