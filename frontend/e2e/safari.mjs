/**
 * Safari walkthrough (`npm run e2e:safari`), through Apple's safaridriver (W3C WebDriver).
 * Puppeteer cannot drive Safari, so this talks WebDriver directly and focuses on what differs
 * between browsers: TIFF previews (only Safari decodes TIFF), PDF rendering, Word / PDF exports built
 * in WebKit, background jobs, pictures, the assistant, language switching and an axe-core scan.
 *
 * Needs: Safari → Settings → Developer → "Allow remote automation", the fake OCR/model servers,
 * the backend pointed at them with APP_ENV=development, the frontend dev server, and the test
 * account (all described in e2e/lib.mjs). Uploaded file names pick the fake's result. Safari opens
 * its own automation window. Downloads are captured in the page (never written to ~/Downloads).
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import { BASE, E2E_PASSWORD, E2E_USER, makePdf, makePng, scenarioName, wait } from './lib.mjs'

const PORT = Number(process.env.SAFARIDRIVER_PORT ?? 4445)
const WD = `http://localhost:${PORT}`
const require = createRequire(import.meta.url)
const axeSource = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8')

/** A small uncompressed RGB TIFF (baseline TIFF, little-endian) with a dark band. */
function makeTiff(width, height) {
  const entries = [
    [256, 3, 1, width], // ImageWidth
    [257, 3, 1, height], // ImageLength
    [258, 3, 3, 134], // BitsPerSample → offset of 8,8,8
    [259, 3, 1, 1], // Compression: none
    [262, 3, 1, 2], // Photometric: RGB
    [273, 4, 1, 140], // StripOffsets
    [277, 3, 1, 3], // SamplesPerPixel
    [278, 3, 1, height], // RowsPerStrip
    [279, 4, 1, width * height * 3], // StripByteCounts
    [284, 3, 1, 1], // PlanarConfiguration: chunky
  ]
  const buffer = Buffer.alloc(140 + width * height * 3)
  buffer.write('II', 0, 'latin1')
  buffer.writeUInt16LE(42, 2)
  buffer.writeUInt32LE(8, 4)
  buffer.writeUInt16LE(entries.length, 8)
  entries.forEach(([tag, type, count, value], i) => {
    const at = 10 + i * 12
    buffer.writeUInt16LE(tag, at)
    buffer.writeUInt16LE(type, at + 2)
    buffer.writeUInt32LE(count, at + 4)
    if (type === 3 && count === 1) buffer.writeUInt16LE(value, at + 8)
    else buffer.writeUInt32LE(value, at + 8)
  })
  buffer.writeUInt32LE(0, 10 + entries.length * 12) // no next IFD
  ;[8, 8, 8].forEach((bits, i) => buffer.writeUInt16LE(bits, 134 + i * 2))
  for (let y = 0; y < height; y++) {
    const band = y > height * 0.3 && y < height * 0.45
    for (let x = 0; x < width; x++) {
      buffer.set(band ? [40, 40, 40] : [250, 246, 235], 140 + (y * width + x) * 3)
    }
  }
  return buffer
}

// ── WebDriver plumbing ──────────────────────────────────────────────────────

const driver = spawn('safaridriver', ['-p', String(PORT)], { stdio: 'ignore' })
let session = null
async function wd(method, path, body) {
  const response = await fetch(`${WD}${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const json = await response.json()
  if (json.value?.error) throw new Error(`${json.value.error}: ${json.value.message}`)
  return json.value
}
const exec = (script, ...args) => wd('POST', `/session/${session}/execute/sync`, { script, args })
const execAsync = (script, ...args) =>
  wd('POST', `/session/${session}/execute/async`, { script, args })
async function waitFor(condition, timeout = 10000) {
  const until = Date.now() + timeout
  while (Date.now() < until) {
    if (await exec(`return Boolean(${condition})`).catch(() => false)) return true
    await wait(200)
  }
  return false
}
const text = () => exec('return document.body.innerText')
const go = async (path) => {
  await wd('POST', `/session/${session}/url`, { url: `${BASE}${path}` })
  await waitFor(`document.querySelector('header')`)
  // Capture runtime errors and downloads (anchor clicks with a download name) from here on.
  await exec(`
    window.__errors = []
    addEventListener('error', (e) => window.__errors.push(String(e.message)))
    addEventListener('unhandledrejection', (e) => window.__errors.push(String(e.reason)))
    window.__downloads = []
    const click = HTMLAnchorElement.prototype.click
    HTMLAnchorElement.prototype.click = function () {
      if (this.download) return window.__downloads.push({ name: this.download, href: this.href })
      return click.call(this)
    }`)
}
const clickText = (selector, label) =>
  exec(
    `const el = [...document.querySelectorAll(arguments[0])].find((x) => x.innerText.trim().startsWith(arguments[1]) && !x.disabled); el?.click(); return Boolean(el)`,
    selector,
    label,
  )
const setValue = (selector, value) =>
  exec(
    `const el = document.querySelector(arguments[0]); const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, arguments[1]); el.dispatchEvent(new Event('input', { bubbles: true }))`,
    selector,
    value,
  )
/** Puts a file into the upload input, as if chosen in the file picker. */
const upload = (name, bytes, type) =>
  exec(
    `const [name, b64, type] = arguments
     const bin = atob(b64); const data = new Uint8Array(bin.length)
     for (let i = 0; i < bin.length; i++) data[i] = bin.charCodeAt(i)
     const transfer = new DataTransfer(); transfer.items.add(new File([data], name, { type }))
     const input = document.querySelector('input[type=file]'); input.files = transfer.files
     input.dispatchEvent(new Event('change', { bubbles: true }))`,
    name,
    Buffer.from(bytes).toString('base64'),
    type,
  )
/**
 * Uploads `file` ([name, bytes, type]) under the name that makes the fake OCR service return
 * `scenario` (e.g. "picture-photo.png"), then processes it and waits for the review page.
 */
async function processScenario(scenario, [name, bytes, type], goal) {
  await go('/upload')
  await upload(scenarioName(scenario, name), bytes, type)
  await wait(600)
  if (goal) await clickText('label', goal)
  await exec(`document.querySelector('button.w-full[class*="from-brand-300"]').click()`)
  return waitFor(
    `location.pathname.startsWith('/review/') && document.querySelector('button[aria-haspopup=menu]')`,
    20000,
  )
}
/** Exports through the menu and returns { name, size, head, text } of the captured file. */
async function exportAs(label) {
  await exec(
    `window.__downloads = []; document.querySelector('button[aria-haspopup=menu]').click()`,
  )
  await waitFor(`document.querySelector('[role=menu]')`)
  await clickText('[role=menuitem]', label)
  if (!(await waitFor(`window.__downloads.length > 0`, 20000))) return null
  return execAsync(
    `const done = arguments[arguments.length - 1]
     const { name, href } = window.__downloads[0]
     fetch(href).then((r) => r.arrayBuffer()).then((buffer) => {
       const bytes = new Uint8Array(buffer)
       done({ name, size: bytes.length, head: String.fromCharCode(...bytes.slice(0, 5)),
              text: new TextDecoder().decode(bytes.slice(0, 4000)) })
     }).catch((e) => done({ name, error: String(e) }))`,
  )
}

const results = []
const check = (name, ok, detail = '') => {
  results.push(Boolean(ok))
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  -- ${detail}` : ''}`)
}

try {
  for (let i = 0; i < 30; i++) {
    if (
      await fetch(`${WD}/status`)
        .then(() => true)
        .catch(() => false)
    )
      break
    await wait(200)
  }
  const created = await wd('POST', '/session', {
    capabilities: { alwaysMatch: { browserName: 'safari' } },
  })
  session = created.sessionId
  await wd('POST', `/session/${session}/window/rect`, { width: 1440, height: 900 })
  console.log(`Safari ${created.capabilities.browserVersion}`)

  // ── Sign in ───────────────────────────────────────────────────────────────
  await wd('POST', `/session/${session}/url`, { url: `${BASE}/upload` })
  await waitFor(`document.querySelector('input[name=username]')`)
  await setValue('input[name=username]', E2E_USER)
  await setValue('input[name=password]', E2E_PASSWORD)
  await exec(`document.querySelector('button[type=submit]').click()`)
  if (!(await waitFor(`document.querySelector('nav[aria-label]')`, 10000))) {
    throw new Error(
      `Could not sign in as ${E2E_USER}. Create the test accounts first (see e2e/lib.mjs).`,
    )
  }

  const pdf = ['three-pages.pdf', makePdf(3), 'application/pdf']
  const png = ['photo.png', makePng(640, 480), 'image/png']
  const tiff = ['scan.tiff', makeTiff(320, 200), 'image/tiff']

  // ── Language ──────────────────────────────────────────────────────────────
  await go('/upload')
  await exec(`localStorage.clear()`)
  await go('/upload')
  await waitFor(`document.body.innerText.includes('Process document')`)
  check('English by default', (await exec(`return document.documentElement.lang`)) === 'en')
  await exec(`document.querySelector('[role=group] button[lang=ms]').click()`)
  check(
    'switch to Bahasa Melayu',
    await waitFor(`document.body.innerText.includes('Proses dokumen')`, 5000),
  )
  await go('/upload')
  check(
    'Bahasa Melayu kept after reload',
    await waitFor(`document.body.innerText.includes('Proses dokumen')`, 5000),
  )
  check(
    'only the language stored',
    JSON.stringify(await exec(`return { ...localStorage }`)) === '{"ocr-platform.language":"ms"}',
  )
  await exec(`document.querySelector('[role=group] button[lang=en]').click()`)
  await waitFor(`document.body.innerText.includes('Process document')`, 5000)

  // ── TIFF: Safari shows the image itself ───────────────────────────────────
  await upload(...tiff)
  const tiffShown = await waitFor(
    `[...document.querySelectorAll('img')].some((i) => i.alt.includes('scan.tiff') && i.complete && i.naturalWidth === 320)`,
    8000,
  )
  check('TIFF preview shows the image (Safari decodes TIFF)', tiffShown)
  check(
    'no "preview not available" card for TIFF',
    !(await text()).includes('Preview not available'),
  )

  // ── PDF preview ───────────────────────────────────────────────────────────
  await upload(...pdf)
  const rendered = await waitFor(
    `(() => { const c = document.querySelector('canvas'); return c && c.width > 100 && document.body.innerText.includes('Page 1 of 3') })()`,
    10000,
  )
  check('PDF preview renders with PDF.js', rendered)

  // ── Process, review, correct ──────────────────────────────────────────────
  check('standard scenario processed', await processScenario('standard', pdf, 'Editable document'))
  check(
    'regions drawn on the preview',
    (await exec(`return document.querySelectorAll('[data-bbox-index]').length`)) > 0,
  )
  check('OCR text shown as returned', (await text()).includes('Community Library Annual Notice'))
  await exec(`document.querySelector('button[aria-label^="Correct this"]').click()`)
  await waitFor(`document.querySelector('textarea')`)
  await setValue('textarea', 'Corrected in Safari')
  await clickText('button', 'Save correction')
  check(
    'correction saved',
    await waitFor(`document.body.innerText.includes('Corrected by you')`, 3000),
  )

  // ── Exports built in WebKit ───────────────────────────────────────────────
  const txt = await exportAs('Plain text')
  check('TXT export with the correction', txt?.text.includes('Corrected in Safari'), txt?.name)
  const word = await exportAs('Word')
  check(
    'Word export is a .docx (zip) file',
    word?.head.startsWith('PK') && /\.docx$/.test(word.name),
    `${word?.name} ${word?.size} bytes`,
  )
  const searchable = await exportAs('Searchable PDF')
  check(
    'searchable PDF export is a PDF',
    searchable?.head === '%PDF-' && searchable.size > 1000,
    `${searchable?.name} ${searchable?.size} bytes`,
  )

  // ── TIFF result: searchable PDF unavailable with a reason ─────────────────
  await processScenario('standard', tiff)
  const pdfItem = await exec(`
    document.querySelector('button[aria-haspopup=menu]').click()
    return null`)
  await waitFor(`document.querySelector('[role=menu]')`)
  const tiffItem = await exec(
    `const item = [...document.querySelectorAll('[role=menuitem]')].find((b) => b.innerText.startsWith('Searchable PDF')); return { disabled: item?.getAttribute('aria-disabled'), text: item?.innerText }`,
  )
  check(
    'TIFF: searchable PDF disabled with the reason',
    tiffItem.disabled === 'true' && tiffItem.text.includes('TIFF'),
    JSON.stringify(tiffItem ?? pdfItem),
  )

  // ── Background job ────────────────────────────────────────────────────────
  await go('/upload')
  await upload(scenarioName('long_document', pdf[0]), pdf[1], pdf[2])
  await wait(500)
  await exec(`document.querySelector('button.w-full[class*="from-brand-300"]').click()`)
  check(
    'long document: background status shown',
    await waitFor(`document.body.innerText.includes('in the background')`, 6000),
  )
  check(
    'long document: 12-page result opens',
    await waitFor(
      `location.pathname.startsWith('/review/') && document.querySelectorAll('nav[aria-label="Result pages"] li').length === 12`,
      20000,
    ),
  )

  // ── Pictures through the proxy ────────────────────────────────────────────
  await processScenario('pictures', png, 'Screen-reader friendly')
  check(
    'picture crops load through the proxy',
    await waitFor(
      `(() => { const imgs = [...document.querySelectorAll('img[src*="/ocr/media/"]')]; return imgs.length > 0 && imgs.every((i) => i.complete && i.naturalWidth > 0) })()`,
      8000,
    ),
  )

  // ── Accessibility scan in WebKit ──────────────────────────────────────────
  await exec(axeSource + '\nreturn true')
  const violations = await execAsync(
    `const done = arguments[arguments.length - 1]
     axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice'] })
       .then((r) => done(r.violations.map((v) => v.id + ' (' + v.nodes.length + ')')))
       .catch((e) => done(['axe failed: ' + e]))`,
  )
  check(
    'axe: no violations on the review page in Safari',
    violations.length === 0,
    violations.join(', '),
  )

  // ── Assistant ─────────────────────────────────────────────────────────────
  await exec(`document.querySelector('button[aria-controls=assistant-panel]').click()`)
  const status = await waitFor(
    `/Ready|unavailable|turned off/.test(document.querySelector('#assistant-panel')?.innerText ?? '')`,
    10000,
  )
  check('assistant panel opens with a status', status)
  if (await exec(`return !document.querySelector('#assistant-panel textarea').disabled`)) {
    await setValue('#assistant-panel textarea', 'Explain OCR in one short sentence.')
    await exec(`document.querySelector('#assistant-panel button[type=submit]').click()`)
    check(
      'assistant answers',
      await waitFor(
        `document.querySelectorAll('[role=log] .whitespace-pre-wrap').length >= 2`,
        90000,
      ),
    )
  }

  const errors = await exec(`return window.__errors`)
  check('no JavaScript errors on the last page', errors.length === 0, errors.join(' | '))
} catch (error) {
  check('walkthrough ran to the end', false, String(error).slice(0, 300))
} finally {
  if (session) await wd('DELETE', `/session/${session}`).catch(() => null)
  driver.kill()
  const passed = results.filter(Boolean).length
  console.log(`\nsafari: ${passed}/${results.length} passed`)
  process.exitCode = passed === results.length ? 0 : 1
}
