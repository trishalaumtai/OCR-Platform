/**
 * Sign-in and stored documents: today's page usage, a result that survives a page reload,
 * corrections saved with it, My documents, Delete, another user who cannot see it, a wrong
 * password, and signing out. Run with `npm run e2e` (see e2e/lib.mjs for the test accounts).
 */
import { strFromU8, unzipSync } from 'fflate'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { BASE, E2E_PASSWORD, E2E_USER_2, signIn, start, wait } from './lib.mjs'

const s = await start('documents')
const {
  page,
  browser,
  check,
  text,
  waitText,
  clickByText,
  setValue,
  processScenario,
  out,
  downloads,
} = s
const shot = (name) => page.screenshot({ path: path.join(out, name) })

// ── Preview draws JPEG 2000 pictures ────────────────────────────────────────
// PDF.js needs its decoders (served from /pdfjs/) for JPEG 2000 and JBIG2 pictures; without them
// those pictures stay blank in the preview. A synthetic PDF whose only content is a red JPEG 2000
// picture covering the page: the preview's centre pixel must be red.
const python =
  process.env.E2E_PYTHON ??
  path.join(
    path.dirname(fileURLToPath(import.meta.url)),
    '..',
    '..',
    'backend',
    '.venv',
    'Scripts',
    'python.exe',
  )
const jpxPdf = s.file('picture-jpx.pdf')
const madeJpx = spawnSync(python, [
  '-c',
  [
    'import io, sys',
    'from PIL import Image',
    'buf = io.BytesIO(); Image.new("RGB", (120, 120), (220, 20, 20)).save(buf, "JPEG2000"); jp2 = buf.getvalue()',
    'content = b"q 300 0 0 300 0 0 cm /Im0 Do Q"',
    'objs = [b"<< /Type /Catalog /Pages 2 0 R >>",',
    '        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",',
    '        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>",',
    '        b"<< /Type /XObject /Subtype /Image /Width 120 /Height 120 /Filter /JPXDecode /Length %d >>\\nstream\\n" % len(jp2) + jp2 + b"\\nendstream",',
    '        b"<< /Length %d >>\\nstream\\n" % len(content) + content + b"\\nendstream"]',
    'out = bytearray(b"%PDF-1.5\\n"); offsets = []',
    'for i, o in enumerate(objs, 1):',
    '    offsets.append(len(out)); out += b"%d 0 obj\\n" % i + o + b"\\nendobj\\n"',
    'xref = len(out)',
    'out += b"xref\\n0 %d\\n0000000000 65535 f \\n" % (len(objs) + 1)',
    'out += b"".join(b"%010d 00000 n \\n" % off for off in offsets)',
    'out += b"trailer\\n<< /Size %d /Root 1 0 R >>\\nstartxref\\n%d\\n%%%%EOF\\n" % (len(objs) + 1, xref)',
    'open(sys.argv[1], "wb").write(out)',
  ].join('\n'),
  jpxPdf,
])
check(
  'preview: JPEG 2000 test PDF created',
  madeJpx.status === 0 && fs.existsSync(jpxPdf),
  String(madeJpx.stderr),
)
if (fs.existsSync(jpxPdf)) {
  await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
  await s.upload('picture-jpx.pdf')
  await page.waitForSelector('canvas', { timeout: 8000 }).catch(() => null)
  const centre = await page
    .waitForFunction(
      () => {
        const canvas = document.querySelector('canvas')
        if (!canvas || !canvas.width) return null
        const [r, g, b] = canvas
          .getContext('2d')
          .getImageData(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2), 1, 1).data
        return r > 150 && g < 100 && b < 100 ? [r, g, b] : null
      },
      { timeout: 10000, polling: 250 },
    )
    .then((h) => h.jsonValue())
    .catch(() => null)
  if (!centre) await shot('00-jpx-preview.png')
  check('preview: JPEG 2000 picture drawn (not blank)', Boolean(centre), JSON.stringify(centre))
}

page.on('dialog', async (dialog) => {
  if (dialog.type() !== 'beforeunload') await dialog.accept() // the Delete confirmation
})

await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await page.evaluate(() => localStorage.clear())
await page.reload({ waitUntil: 'networkidle0' })

const pagesUsed = async () => {
  const match = /(\d+) \/ (\d+) pages today/.exec(await text())
  return match ? Number(match[1]) : null
}
// ── Signed in: usage shown ──────────────────────────────────────────────────
check('usage: pages-today chip shown', await waitText('pages today', 5000))
check('usage: line under the Process button', await waitText('pages left today', 5000))

// ── Privacy notice and page (EN and BM) ─────────────────────────────────────
check(
  'privacy: notice on the upload page states the retention period',
  await waitText('They are kept for 24 hours so you can review them', 5000),
)
await page.click('[role=group] button[lang=ms]')
check(
  'privacy: notice in Bahasa Melayu',
  await waitText('Ia disimpan selama 24 jam supaya anda boleh menyemaknya', 5000),
)
await page.click('[role=group] button[lang=en]')
await waitText('They are kept for 24 hours', 5000)
await clickByText('a', 'How your documents are handled')
check('privacy: the link opens the privacy page', await waitText('Where documents are read', 5000))
// The retention section appears once the platform's settings have loaded.
await waitText('24 hours after upload', 5000)
const privacyText = await text()
check(
  'privacy: page describes this installation (OCR service, 24 h, assistant opt-in or off)',
  privacyText.includes('Documents are sent to the OCR service run by this platform') &&
    !privacyText.includes('demonstration mode') &&
    privacyText.includes('24 hours after upload') &&
    // The test backend may run with the assistant on (opt-in wording) or off.
    (privacyText.includes('unless you tick') || privacyText.includes('assistant is turned off')),
)
check(
  'privacy: page lists the copies it cannot delete',
  privacyText.includes('stay on the OCR service'),
)
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
const usedBefore = await pagesUsed()

// ── Process, correct, reload ────────────────────────────────────────────────
check('process: review opened', await processScenario('multi_page'))
const reviewUrl = page.url()
const jobId = new URL(reviewUrl).pathname.split('/').pop()
check('process: the URL names the document', /^[A-Za-z0-9_-]{8,}$/.test(jobId ?? ''), reviewUrl)
check('process: expiry shown', (await text()).includes('Deleted automatically on'))
await wait(500)
const usedAfter = await pagesUsed()
check(
  'usage: the 3-page PDF cost 3 pages',
  usedBefore !== null && usedAfter === usedBefore + 3,
  `${usedBefore} -> ${usedAfter}`,
)

await clickByText('[role=tab]', 'Document')
await wait(200)
await (await page.$('button[aria-label^="Correct this"]'))?.click()
await page.waitForSelector('textarea', { timeout: 3000 })
await setValue('textarea', 'PERSISTED CORRECTION')
await clickByText('button', 'Save correction')
check('correct: saved to the server', await s.waitCorrectionsSaved(4000))

await page.reload({ waitUntil: 'networkidle0' })
check('reload: still on the same document', page.url() === reviewUrl)
check(
  'reload: the result is back',
  await page
    .waitForFunction(
      () =>
        document.querySelector('button[aria-haspopup=menu]') &&
        document.querySelectorAll('[role=tab]').length >= 2, // Tables only when there are tables
      { timeout: 8000 },
    )
    .then(() => true)
    .catch(() => false),
)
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
// Wait for the list itself: the file name is still on screen from the review page meanwhile.
await page
  .waitForFunction(
    () => location.pathname === '/documents' && !document.querySelector('main .animate-spin'),
    { timeout: 8000 },
  )
  .catch(() => null)
check('list: shows the document', await waitText('multi_page-three-pages.pdf', 5000))
t = await text()
check('list: status and expiry', t.includes('Ready') && t.includes('Deleted automatically on'))
await shot('my-documents.png')
// This document's own link: the Batches section above the list has "Open" links too.
await page.click(`a[href="/review/${jobId}"]`)
check(
  'list: Open goes to the review page',
  await page
    .waitForFunction((id) => location.pathname === `/review/${id}`, { timeout: 5000 }, jobId)
    .then(() => true)
    .catch(() => false),
)

// ── Another user cannot see it ──────────────────────────────────────────────
const other = await browser.createBrowserContext()
const stranger = await other.newPage()
await stranger.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
check(
  'sign-in: a new browser sees the sign-in page, not documents',
  (await stranger.evaluate(() => document.body.innerText)).includes(
    'Accounts are created by your administrator',
  ),
)
await stranger.type('input[name=username]', E2E_USER_2)
await stranger.type('input[name=password]', 'not the password')
await stranger.click('button[type=submit]')
await wait(800)
check(
  'sign-in: wrong password is refused with a clear message',
  (await stranger.evaluate(() => document.body.innerText)).includes(
    'The username or password is not correct',
  ),
)
check('sign-in: as the second user', await signIn(stranger, E2E_USER_2, E2E_PASSWORD))
await stranger.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
await wait(500)
check(
  'privacy: the other user does not see this document',
  (await stranger.$(`a[href="/review/${jobId}"]`)) === null,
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

// ── ZIP of several documents, prepared on the server ────────────────────────
await page.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
check('zip: panel shown on My documents', await waitText('Download several documents', 5000))
check(
  'zip: only one "select all" on My documents',
  !(await text()).includes('Select all completed'),
)
await clickByText('[data-testid=selection-bar] button', 'Select all')
await page.select('[data-testid=zip-export] select', 'txt')
const zipsBefore = new Set(fs.readdirSync(downloads))
await clickByText('button', 'Download as ZIP')
const zipReady = await page
  .waitForFunction(
    () =>
      [...document.querySelectorAll('[data-testid=zip-export] button')].some(
        (b) => b.getAttribute('aria-label')?.startsWith('Download ZIP') && !b.disabled,
      ),
    { timeout: 30000 },
  )
  .then(() => true)
  .catch(() => false)
check('zip: export prepared and ready', zipReady)
await page.evaluate(() =>
  [...document.querySelectorAll('[data-testid=zip-export] button')]
    .find((b) => b.getAttribute('aria-label')?.startsWith('Download ZIP'))
    ?.click(),
)
let zipName = null
for (let i = 0; i < 100 && !zipName; i++) {
  await wait(100)
  zipName = fs
    .readdirSync(downloads)
    .find((f) => !zipsBefore.has(f) && f.endsWith('.zip') && !f.endsWith('.crdownload'))
}
check('zip: downloaded as OCR_Batch_Results.zip', zipName === 'OCR_Batch_Results.zip', zipName)
if (zipName) {
  await wait(300)
  const entries = unzipSync(new Uint8Array(fs.readFileSync(path.join(downloads, zipName))))
  const names = Object.keys(entries)
  const summary = JSON.parse(
    strFromU8(entries['OCR_Batch_Results/batch_summary.json'] ?? new Uint8Array()) || '{}',
  )
  check(
    'zip: one text file per document plus batch_summary.json',
    names.every((n) => n.startsWith('OCR_Batch_Results/')) &&
      names.some((n) => n.endsWith('.txt')) &&
      summary.format === 'txt' &&
      summary.exported >= 1,
    names.join(','),
  )
  check(
    'zip: summary has no file contents or owner details',
    !/owner|stored_as|sha256/.test(JSON.stringify(summary)),
  )
}
await page.goto(reviewUrl, { waitUntil: 'networkidle0' })
await wait(500)

// ── Delete ──────────────────────────────────────────────────────────────────
await clickByText('button', 'Delete')
check(
  'delete: goes to My documents',
  await page
    .waitForFunction(() => location.pathname === '/documents', { timeout: 5000 })
    .then(() => true)
    .catch(() => false),
)
await wait(500)
check('delete: gone from the list', (await page.$(`a[href="/review/${jobId}"]`)) === null)
await page.goto(reviewUrl, { waitUntil: 'networkidle0' })
check('delete: the old link says it is gone', await waitText('no longer available', 5000))
await wait(300)
check('delete: deleting gave no pages back', (await pagesUsed()) === usedAfter)

// ── Sign out ────────────────────────────────────────────────────────────────
await clickByText('button', 'Sign out')
check(
  'sign-out: back to the sign-in page',
  await waitText('Accounts are created by your administrator', 5000),
)
await page.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
check(
  'sign-out: documents are not shown any more',
  (await text()).includes('Sign in') && (await page.$('nav[aria-label]')) === null,
)

// On purpose: the deleted document's link answers 404, the wrong password 401.
await s.finish({ ignoreConsole: [/status of 404/, /status of 401/] })
