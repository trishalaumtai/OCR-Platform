// Export QA: screenshot the HTML samples (and the Markdown samples, rendered to HTML by
// render_markdown.py) in headless Chrome, into qa/exports/screenshots/html/.
//
//   node qa/exports/screenshot_html.mjs
//
// Uses the frontend's puppeteer-core and the installed Chrome (CHROME_PATH, or the usual place),
// as the frontend's browser tests do. Files are opened from disk; the
// exported HTML loads nothing from the network (its CSP is default-src 'none').
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const require = createRequire(path.join(here, '..', '..', 'frontend', 'package.json'))
const puppeteer = require('puppeteer-core')
const chrome =
  process.env.CHROME_PATH ||
  [
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    path.join(process.env.LOCALAPPDATA ?? '', 'Google', 'Chrome', 'Application', 'chrome.exe'),
    '/usr/bin/google-chrome',
  ].find((p) => fs.existsSync(p))
const out = path.join(here, 'screenshots', 'html')
fs.mkdirSync(out, { recursive: true })

const pages = []
for (const dir of ['samples', 'screenshots/markdown-html']) {
  const folder = path.join(here, dir)
  if (!fs.existsSync(folder)) continue
  for (const entry of fs.readdirSync(folder, { withFileTypes: true })) {
    const full = path.join(folder, entry.name)
    if (entry.isDirectory()) {
      for (const f of fs.readdirSync(full)) if (f.endsWith('.html')) pages.push(path.join(full, f))
    } else if (entry.name.endsWith('.html')) pages.push(full)
  }
}

const browser = await puppeteer.launch({ headless: true, executablePath: chrome })
try {
  const page = await browser.newPage()
  const requests = []
  page.on('request', (r) => {
    if (!r.url().startsWith('file:') && !r.url().startsWith('data:')) requests.push(r.url())
  })
  for (const [label, width] of [
    ['desktop', 1100],
    ['phone', 390],
  ]) {
    await page.setViewport({ width, height: 900 })
    for (const file of pages) {
      await page.goto(pathToFileURL(file).href, { waitUntil: 'load' })
      const name = `${path.basename(file, '.html')}-${label}.png`
      await page.screenshot({ path: path.join(out, name), fullPage: true })
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
      )
      console.log(`${label}\t${path.relative(here, file)}\t${overflow ? 'SCROLLS SIDEWAYS' : 'fits'}`)
    }
  }
  console.log(`network requests: ${requests.length}`)
} finally {
  await browser.close()
}
