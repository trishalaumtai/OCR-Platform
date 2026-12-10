/**
 * Shared helpers for the browser walkthroughs (npm run e2e).
 *
 * They drive the real app in headless Chrome against the running dev servers, so they need:
 *   - backend on :8000 with OCR_MOCK_MODE=true and APP_ENV=development (mock scenario picker)
 *   - frontend dev server on :5173
 *   - Google Chrome installed (or CHROME_PATH pointing at a Chrome/Chromium binary)
 *   - two test accounts (there is no sign-up), created once in the backend's database:
 *       cd backend && echo "$E2E_PASSWORD" | .venv/bin/python -m scripts.users create e2e-user --password-stdin
 *       cd backend && echo "$E2E_PASSWORD" | .venv/bin/python -m scripts.users create e2e-user-2 --password-stdin
 *     (names and password from E2E_USERNAME, E2E_USERNAME_2, E2E_PASSWORD; defaults below), and
 *     limits high enough for the walkthroughs, e.g. OCR_USER_RATE_LIMIT_PER_MINUTE=1000,
 *     OCR_IP_RATE_LIMIT_PER_MINUTE=1000, OCR_DAILY_PAGE_QUOTA=100000, LOGIN_RATE_LIMIT_PER_MINUTE=100,
 *     OCR_MAX_ACTIVE_JOBS_PER_USER=50, ASSISTANT_RATE_LIMIT_PER_MINUTE=1000 (all suites share e2e-user).
 *     Start uvicorn with --no-proxy-headers, and preferably DATA_DIR pointing at a throwaway folder
 *     and DATABASE_SCHEMA=e2e (its own PostgreSQL schema; pass --schema e2e to scripts.users too).
 * Test documents are generated here, so no binary files are kept in the repository.
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'
import puppeteer from 'puppeteer-core'

export const BASE = process.env.E2E_BASE_URL ?? 'http://localhost:5173'
export const API = process.env.E2E_API_URL ?? 'http://localhost:8000/api'
/**
 * `E2E_BROWSER=firefox` runs the walkthroughs in Firefox (FIREFOX_PATH, or puppeteer's cache).
 * Known issue: the puppeteer-downloaded Firefox 161 on macOS exits with "Could not find profile
 * folder" at start-up (see docs/DEVELOPMENT_LOG.md). Safari has its own script: e2e/safari.mjs.
 */
export const BROWSER = process.env.E2E_BROWSER === 'firefox' ? 'firefox' : 'chrome'
const CHROME =
  process.env.CHROME_PATH ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
function findFirefox() {
  if (process.env.FIREFOX_PATH) return process.env.FIREFOX_PATH
  const cache = path.join(os.homedir(), '.cache', 'puppeteer', 'firefox')
  const build = fs.existsSync(cache) ? fs.readdirSync(cache).sort().at(-1) : null
  return build ? path.join(cache, build, 'Firefox.app', 'Contents', 'MacOS', 'firefox') : ''
}
const EXECUTABLE = BROWSER === 'firefox' ? findFirefox() : CHROME

export const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

export const E2E_USER = process.env.E2E_USERNAME ?? 'e2e-user'
export const E2E_USER_2 = process.env.E2E_USERNAME_2 ?? 'e2e-user-2'
export const E2E_PASSWORD = process.env.E2E_PASSWORD ?? 'e2e test password'

/** Signs `page` in through the sign-in form; resolves true once the app shell is showing. */
export async function signIn(page, username = E2E_USER, password = E2E_PASSWORD) {
  await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
  const form = await page
    .waitForSelector('input[name=username]', { timeout: 8000 })
    .catch(() => null)
  if (!form) return false
  await page.type('input[name=username]', username)
  await page.type('input[name=password]', password)
  await page.click('button[type=submit]')
  return page
    .waitForSelector('nav[aria-label]', { timeout: 8000 })
    .then(() => true)
    .catch(() => false)
}

// ── Test documents ──────────────────────────────────────────────────────────

/** A valid PDF with one line of text per page ("Test page N"). */
export function makePdf(pageCount) {
  const objects = []
  const kids = []
  objects[1] = '<< /Type /Catalog /Pages 2 0 R >>'
  objects[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'
  for (let i = 0; i < pageCount; i++) {
    const pageId = 4 + i * 2
    const contentId = pageId + 1
    const stream = `BT /F1 28 Tf 72 720 Td (Test page ${i + 1}) Tj ET`
    objects[pageId] =
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] ` +
      `/Resources << /Font << /F1 3 0 R >> >> /Contents ${contentId} 0 R >>`
    objects[contentId] = `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`
    kids.push(`${pageId} 0 R`)
  }
  objects[2] = `<< /Type /Pages /Kids [${kids.join(' ')}] /Count ${pageCount} >>`
  let pdf = '%PDF-1.4\n'
  const offsets = []
  for (let id = 1; id < objects.length; id++) {
    offsets[id] = pdf.length
    pdf += `${id} 0 obj\n${objects[id]}\nendobj\n`
  }
  const xref = pdf.length
  pdf += `xref\n0 ${objects.length}\n0000000000 65535 f \n`
  for (let id = 1; id < objects.length; id++) {
    pdf += `${String(offsets[id]).padStart(10, '0')} 00000 n \n`
  }
  pdf += `trailer\n<< /Size ${objects.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`
  return Buffer.from(pdf, 'latin1')
}

/** A valid PNG (solid colour with a darker band, so it is visibly an image). */
export function makePng(width, height) {
  const chunk = (type, data) => {
    const length = Buffer.alloc(4)
    length.writeUInt32BE(data.length)
    const body = Buffer.concat([Buffer.from(type, 'latin1'), data])
    const crc = Buffer.alloc(4)
    crc.writeUInt32BE(zlib.crc32(body))
    return Buffer.concat([length, body, crc])
  }
  const header = Buffer.alloc(13)
  header.writeUInt32BE(width, 0)
  header.writeUInt32BE(height, 4)
  header[8] = 8 // bit depth
  header[9] = 2 // RGB
  const rows = []
  for (let y = 0; y < height; y++) {
    const row = Buffer.alloc(1 + width * 3)
    const band = y > height * 0.2 && y < height * 0.3
    for (let x = 0; x < width; x++) row.set(band ? [60, 60, 60] : [250, 246, 235], 1 + x * 3)
    rows.push(row)
  }
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header),
    chunk('IDAT', zlib.deflateSync(Buffer.concat(rows))),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

/**
 * A valid little-endian TIFF: `frames` grey pages of width x height (uncompressed, 8-bit), so the
 * server can count its pages and read its image size.
 */
export function makeTiff(width = 8, height = 8, frames = 1) {
  const entries = 9
  const ifdSize = 2 + entries * 12 + 4
  const pixels = width * height
  const parts = [Buffer.from([0x49, 0x49, 0x2a, 0x00, 0x08, 0x00, 0x00, 0x00])]
  let offset = 8
  for (let frame = 0; frame < frames; frame++) {
    const stripOffset = offset + ifdSize
    const next = frame < frames - 1 ? stripOffset + pixels : 0
    const ifd = Buffer.alloc(ifdSize)
    ifd.writeUInt16LE(entries, 0)
    const tags = [
      [256, 3, width], // ImageWidth
      [257, 3, height], // ImageLength
      [258, 3, 8], // BitsPerSample
      [259, 3, 1], // Compression: none
      [262, 3, 1], // PhotometricInterpretation: black is zero
      [273, 4, stripOffset], // StripOffsets
      [277, 3, 1], // SamplesPerPixel
      [278, 3, height], // RowsPerStrip
      [279, 4, pixels], // StripByteCounts
    ]
    tags.forEach(([tag, type, value], index) => {
      const at = 2 + index * 12
      ifd.writeUInt16LE(tag, at)
      ifd.writeUInt16LE(type, at + 2)
      ifd.writeUInt32LE(1, at + 4)
      if (type === 3) ifd.writeUInt16LE(value, at + 8)
      else ifd.writeUInt32LE(value, at + 8)
    })
    ifd.writeUInt32LE(next, 2 + entries * 12)
    parts.push(ifd, Buffer.alloc(pixels, 200))
    offset = stripOffset + pixels
  }
  return Buffer.concat(parts)
}

/** Writes the test documents to a new temporary folder and returns its path. */
export function makeTestFiles() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ocr-e2e-files-'))
  fs.writeFileSync(path.join(dir, 'three-pages.pdf'), makePdf(3))
  fs.writeFileSync(path.join(dir, 'twelve-pages.pdf'), makePdf(12))
  fs.writeFileSync(path.join(dir, 'photo.png'), makePng(640, 480))
  fs.writeFileSync(path.join(dir, 'small.png'), makePng(64, 48))
  fs.writeFileSync(path.join(dir, 'notes.docx'), Buffer.from('PK\u0003\u0004 not a real document'))
  fs.writeFileSync(path.join(dir, 'empty.png'), Buffer.alloc(0))
  return dir
}

// ── Browser session ─────────────────────────────────────────────────────────

/**
 * Starts the browser (Chrome by default) and returns the page plus helpers. `check(name, ok, detail)` records a result;
 * `finish()` prints the summary, closes the browser and sets the exit code.
 */
export async function start(suite) {
  if (!EXECUTABLE || !fs.existsSync(EXECUTABLE)) {
    console.error(
      BROWSER === 'firefox'
        ? 'Firefox not found. Install it with `npx @puppeteer/browsers install firefox@stable --path ~/.cache/puppeteer` or set FIREFOX_PATH.'
        : `Chrome not found at ${CHROME}. Set CHROME_PATH to a Chrome or Chromium binary.`,
    )
    process.exit(2)
  }
  const files = makeTestFiles()
  const out = fs.mkdtempSync(path.join(os.tmpdir(), `ocr-e2e-${suite}-`))
  const downloads = path.join(out, 'downloads')
  fs.mkdirSync(downloads)

  const browser =
    BROWSER === 'firefox'
      ? await puppeteer.launch({
          browser: 'firefox',
          executablePath: EXECUTABLE,
          headless: true,
          // Save every download straight into `downloads`, without asking or opening PDFs inline.
          extraPrefsFirefox: {
            'browser.download.dir': downloads,
            'browser.download.folderList': 2,
            'browser.download.useDownloadDir': true,
            'browser.download.always_ask_before_handling_new_types': false,
            'browser.helperApps.neverAsk.saveToDisk':
              'application/pdf,application/json,text/plain,text/csv,text/markdown,application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'pdfjs.disabled': true,
          },
        })
      : await puppeteer.launch({ executablePath: EXECUTABLE, headless: true })
  const page = await browser.newPage()
  if (BROWSER === 'chrome') {
    const cdp = await page.createCDPSession()
    await cdp.send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads })
  }
  await page.setViewport({ width: 1440, height: 900 })

  // "Leave page?" warnings appear when corrections exist (intended); the walkthroughs leave anyway.
  page.on('dialog', async (dialog) => {
    if (dialog.type() === 'beforeunload') await dialog.accept()
  })
  const consoleErrors = []
  page.on('console', (m) => m.type() === 'error' && consoleErrors.push(m.text()))
  page.on('pageerror', (e) => consoleErrors.push(String(e)))
  const foreignRequests = []
  page.on('request', (r) => {
    const url = new URL(r.url())
    const local = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
    if ((url.protocol.startsWith('http') && !local) || url.port === '11434') {
      foreignRequests.push(r.url())
    }
  })

  const results = []
  const check = (name, ok, detail = '') => {
    results.push(Boolean(ok))
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  -- ${detail}` : ''}`)
  }

  if (!(await signIn(page))) {
    console.error(
      `Could not sign in as ${E2E_USER}. Create the test accounts first (see e2e/lib.mjs).`,
    )
    await browser.close()
    process.exit(2)
  }
  // The 401 from "who is signed in?" on the first visit is expected; start counting afterwards.
  consoleErrors.length = 0
  sessionCookie = (await page.cookies(`${API}/`)).map((c) => `${c.name}=${c.value}`).join('; ')

  const helpers = {
    page,
    browser,
    files,
    out,
    downloads,
    check,
    consoleErrors,
    foreignRequests,
    file: (name) => path.join(files, name),
    text: () => page.evaluate(() => document.body.innerText),
    waitText: (value, timeout = 8000) =>
      page
        .waitForFunction((s) => document.body.innerText.includes(s), { timeout }, value)
        .then(() => true)
        .catch(() => false),
    /** Clicks the first enabled element matching `selector` whose text starts with `label`. */
    clickByText: (selector, label) =>
      page.evaluate(
        (sel, l) => {
          const el = [...document.querySelectorAll(sel)].find(
            (x) => x.innerText.trim().startsWith(l) && !x.disabled,
          )
          el?.click()
          return Boolean(el)
        },
        selector,
        label,
      ),
    /** Sets an input/textarea value the way React notices. */
    setValue: (selector, value) =>
      page.evaluate(
        (sel, v) => {
          const el = document.querySelector(sel)
          if (!el) throw new Error(`no element for ${sel}`)
          const proto =
            el instanceof HTMLTextAreaElement
              ? HTMLTextAreaElement.prototype
              : HTMLInputElement.prototype
          Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, v)
          el.dispatchEvent(new Event('input', { bubbles: true }))
        },
        selector,
        value,
      ),
    /** Chooses a value in the development-only mock scenario picker. */
    setScenario: (value) =>
      page.evaluate((v) => {
        const select = [...document.querySelectorAll('select')].find((s) =>
          [...s.options].some((o) => o.value === 'multi_page'),
        )
        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(select, v)
        select.dispatchEvent(new Event('change', { bubbles: true }))
      }, value),
    async upload(name) {
      const input = await page.waitForSelector('input[type=file]')
      await input.uploadFile(path.join(files, name))
      await wait(400)
    },
    /** Upload page → choose scenario (and goal) → Process → wait for the review page. */
    async processScenario(scenario, { file = 'three-pages.pdf', goal = null, fresh = true } = {}) {
      if (fresh) {
        await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
        await helpers.upload(file)
        await page.waitForSelector('canvas, img[alt]', { timeout: 8000 }).catch(() => null)
      }
      await helpers.setScenario(scenario)
      if (goal) await helpers.clickByText('label', goal)
      await page.evaluate(() =>
        document.querySelector('button.w-full[class*="from-brand-300"]')?.click(),
      )
      const ok = await page
        .waitForFunction(() => location.pathname.startsWith('/review/'), { timeout: 15000 })
        .then(() => true)
        .catch(() => false)
      await wait(700)
      return ok
    },
    /** Downloads one export format through the Export menu; returns { name, content }. */
    async exportAs(label) {
      // New files, or files overwritten in place (Chrome reuses the name of an earlier export).
      const stamp = () =>
        new Map(
          fs.readdirSync(downloads).map((f) => [f, fs.statSync(path.join(downloads, f)).mtimeMs]),
        )
      const before = stamp()
      await page.click('button[aria-haspopup=menu]')
      await page.waitForSelector('[role=menu]')
      await helpers.clickByText('[role=menuitem]', label)
      for (let i = 0; i < 150; i++) {
        await wait(100)
        const changed = [...stamp()].find(
          ([f, mtime]) => !f.endsWith('.crdownload') && before.get(f) !== mtime,
        )
        if (changed) {
          const full = path.join(downloads, changed[0])
          await wait(200)
          return { name: changed[0], content: fs.readFileSync(full), path: full }
        }
      }
      return null
    },
    /** Labels of the Export menu items and whether each is disabled. */
    async menuItems() {
      await page.click('button[aria-haspopup=menu]')
      await page.waitForSelector('[role=menu]')
      const items = await page.evaluate(() =>
        [...document.querySelectorAll('[role=menuitem]')].map((b) => ({
          label: b.innerText.split('\n')[0],
          disabled: b.disabled || b.getAttribute('aria-disabled') === 'true',
        })),
      )
      await page.keyboard.press('Escape')
      return items
    },
    async finish({ ignoreConsole = [] } = {}) {
      const unexpected = consoleErrors.filter((e) => !ignoreConsole.some((re) => re.test(e)))
      check(
        'no requests to any host other than localhost',
        foreignRequests.length === 0,
        foreignRequests.slice(0, 3).join(' '),
      )
      check(
        'no unexpected console errors',
        unexpected.length === 0,
        unexpected.slice(0, 3).join(' | '),
      )
      await browser.close()
      const passed = results.filter(Boolean).length
      console.log(
        `\n${suite} [${BROWSER}]: ${passed}/${results.length} passed (screenshots and downloads: ${out})`,
      )
      process.exitCode = passed === results.length ? 0 : 1
    },
  }
  return helpers
}

/** GET a backend endpoint as JSON (for checks that do not need the browser). */
let sessionCookie = ''

/** fetch() against the backend from Node, signed in as the walkthrough's user. */
export function apiFetch(pathname, init = {}) {
  return fetch(`${API}${pathname}`, {
    ...init,
    headers: { ...init.headers, Cookie: sessionCookie },
  })
}

export async function api(pathname) {
  return (await apiFetch(pathname)).json()
}
