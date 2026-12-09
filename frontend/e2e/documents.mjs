/**
 * Stored documents: a result survives a page reload, corrections are saved with it, My documents
 * lists it, Delete removes it at once, and another browser (another session cookie) cannot see it.
 * Run with `npm run e2e` (see e2e/lib.mjs).
 */
import path from 'node:path'
import { BASE, start, wait } from './lib.mjs'

const s = await start('documents')
const { page, browser, check, text, waitText, clickByText, setValue, processScenario, out } = s
const shot = (name) => page.screenshot({ path: path.join(out, name) })

page.on('dialog', async (dialog) => {
  if (dialog.type() !== 'beforeunload') await dialog.accept() // the Delete confirmation
})

await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await page.evaluate(() => localStorage.clear())

// ── Process, correct, reload ────────────────────────────────────────────────
check('process: review opened', await processScenario('multi_page', { goal: 'Just the text' }))
const reviewUrl = page.url()
const jobId = new URL(reviewUrl).pathname.split('/').pop()
check('process: the URL names the document', /^[A-Za-z0-9_-]{8,}$/.test(jobId ?? ''), reviewUrl)
check('process: expiry shown', (await text()).includes('Deleted automatically on'))

await clickByText('[role=tab]', 'Document')
await wait(200)
await (await page.$('button[aria-label^="Correct this"]'))?.click()
await page.waitForSelector('textarea', { timeout: 3000 })
await setValue('textarea', 'PERSISTED CORRECTION')
await clickByText('button', 'Save correction')
check('correct: saved to the server', await waitText('Saved.', 4000))

await page.reload({ waitUntil: 'networkidle0' })
check('reload: still on the same document', page.url() === reviewUrl)
check('reload: the result is back', await waitText('Simulated result', 8000))
let t = await text()
check('reload: the correction is back', t.includes('PERSISTED CORRECTION'))
check('reload: correction count shown', t.includes('You have made'))
check(
  'reload: the original file is shown again',
  Boolean(await page.waitForSelector('canvas', { timeout: 8000 }).catch(() => null)),
)
await shot('reloaded.png')

// ── My documents ────────────────────────────────────────────────────────────
await clickByText('a', 'My documents')
check('list: shows the document', await waitText('three-pages.pdf', 5000))
t = await text()
check('list: status and expiry', t.includes('Ready') && t.includes('Deleted automatically on'))
await shot('my-documents.png')
await clickByText('a', 'Open')
check(
  'list: Open goes to the review page',
  await page
    .waitForFunction((id) => location.pathname === `/review/${id}`, { timeout: 5000 }, jobId)
    .then(() => true)
    .catch(() => false),
)

// ── Another browser cannot see it ───────────────────────────────────────────
const other = await browser.createBrowserContext()
const stranger = await other.newPage()
await stranger.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
await wait(500)
const strangerText = await stranger.evaluate(() => document.body.innerText)
check(
  'privacy: another browser sees no documents',
  strangerText.includes('No documents yet') && !strangerText.includes('three-pages.pdf'),
)
await stranger.goto(reviewUrl, { waitUntil: 'networkidle0' })
await wait(800)
check(
  'privacy: another browser cannot open the link',
  (await stranger.evaluate(() => document.body.innerText)).includes(
    'This document is no longer available',
  ),
)
await other.close()

// ── Delete ──────────────────────────────────────────────────────────────────
await clickByText('button', 'Delete')
check(
  'delete: goes to My documents',
  await page
    .waitForFunction(() => location.pathname === '/documents', { timeout: 5000 })
    .then(() => true)
    .catch(() => false),
)
check('delete: the list is empty', await waitText('No documents yet', 5000))
await page.goto(reviewUrl, { waitUntil: 'networkidle0' })
check('delete: the old link says it is gone', await waitText('no longer available', 5000))

// The deleted document's link answers 404 on purpose.
await s.finish({ ignoreConsole: [/status of 404/] })
