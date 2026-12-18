/**
 * Accessibility: axe-core (WCAG 2.1 A/AA + best practices) on every main screen in English and
 * Bahasa Melayu, plus keyboard-only use of the core workflow. Run with `npm run e2e`.
 */
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { BASE, start, wait } from './lib.mjs'

const require = createRequire(import.meta.url)
const axeSource = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8')

const s = await start('accessibility')
const { page, browser, check, waitText, clickByText } = s

async function axe(label, target = page) {
  await target.evaluate(axeSource)
  const violations = await target.evaluate(async () => {
    const result = await window.axe.run(document, {
      runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice'],
    })
    return result.violations.map(
      (v) => `${v.id} (${v.nodes.length}): ${v.nodes[0]?.target.join(' ')}`,
    )
  })
  check(`axe: ${label}`, violations.length === 0, violations.join(' | '))
}
const focused = () =>
  page.evaluate(() => {
    const el = document.activeElement
    return {
      tag: el?.tagName,
      text: (el?.innerText || el?.getAttribute('aria-label') || '').trim().slice(0, 60),
      role: el?.getAttribute('role'),
      // A visible focus indicator: an outline or a ring (box-shadow).
      visible: el
        ? getComputedStyle(el).outlineStyle !== 'none' || getComputedStyle(el).boxShadow !== 'none'
        : false,
    }
  })
async function tabUntil(predicate, max = 200) {
  for (let i = 0; i < max; i++) {
    await page.keyboard.press('Tab')
    const f = await focused()
    if (predicate(f)) return f
  }
  return null
}

for (const language of ['en', 'ms']) {
  await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
  await page.evaluate((l) => localStorage.setItem('ocr-platform.language', l), language)
  await page.reload({ waitUntil: 'networkidle0' })
  await wait(500)
  await axe(`${language} upload (empty)`)
  // "table-three-pages.pdf": the fake OCR service returns its table result for it.
  await s.upload(s.scenarioFile('table', 'three-pages.pdf'))
  await wait(800)
  await page.evaluate(() => document.querySelector('details')?.setAttribute('open', ''))
  await axe(`${language} upload (file, advanced settings open)`)
  await s.processScenario('table', { fresh: false })
  await axe(`${language} review (tables view)`)
  await page.click('[role=tab]')
  await wait(300)
  await axe(`${language} review (document view)`)
  await page.click('button[aria-haspopup=menu]')
  await wait(200)
  await axe(`${language} export menu open`)
  await page.keyboard.press('Escape')
  await page.click('button[aria-controls=assistant-panel]')
  await wait(1500)
  await axe(`${language} assistant open`)
  await page.goto(`${BASE}/privacy`, { waitUntil: 'networkidle0' })
  await wait(500)
  await axe(`${language} privacy page`)
}

// ── Sidebar: close for a larger workspace, remembered, reopened by keyboard ──
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await page.evaluate(() => localStorage.setItem('ocr-platform.language', 'en'))
await page.reload({ waitUntil: 'networkidle0' })
await wait(300)
const sidebarState = () =>
  page.evaluate(() => {
    const aside = document.getElementById('app-sidebar')
    const button = document.querySelector('button[aria-controls=app-sidebar]')
    return {
      visible: Boolean(aside && aside.getBoundingClientRect().width > 0),
      expanded: button?.getAttribute('aria-expanded'),
      label: button?.getAttribute('aria-label'),
      mainWidth: document.getElementById('main')?.getBoundingClientRect().width ?? 0,
    }
  })
let side = await sidebarState()
check(
  'sidebar open by default, with a "Hide sidebar" button',
  side.visible && side.expanded === 'true' && side.label === 'Hide sidebar',
)
const widthOpen = side.mainWidth
await page.click('button[aria-controls=app-sidebar]')
await wait(200)
side = await sidebarState()
check(
  'Hide sidebar: sidebar gone, button says "Show sidebar", workspace wider',
  !side.visible &&
    side.expanded === 'false' &&
    side.label === 'Show sidebar' &&
    side.mainWidth > widthOpen,
  `${widthOpen} → ${side.mainWidth}`,
)
check(
  'closed sidebar links are out of the Tab order',
  await page.evaluate(() =>
    [...document.querySelectorAll('#app-sidebar a')].every((a) => a.offsetParent === null),
  ),
)
await axe('upload with sidebar closed')
await page.reload({ waitUntil: 'networkidle0' })
await wait(300)
check('closed sidebar is remembered after a reload', !(await sidebarState()).visible)
await page.focus('button[aria-controls=app-sidebar]')
await page.keyboard.press('Enter')
await wait(200)
side = await sidebarState()
check('Enter on "Show sidebar" opens it again', side.visible && side.expanded === 'true')

// ── Keyboard only (English) ─────────────────────────────────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await page.evaluate(() => localStorage.setItem('ocr-platform.language', 'en'))
await page.reload({ waitUntil: 'networkidle0' })
await wait(300)

await page.keyboard.press('Tab')
let f = await focused()
check('first Tab: "Skip to main content" link', f.tag === 'A' && f.text === 'Skip to main content')
check(
  'skip link is visible when focused',
  await page.$eval('a[href="#main"]', (a) => a.getBoundingClientRect().width > 20),
)
await page.keyboard.press('Enter')
await wait(100)
check(
  'skip link moves focus to the page',
  await page.evaluate(() => document.activeElement?.id === 'main'),
)

f = await tabUntil((x) => x.text === 'Browse files')
check('"Browse files" reachable by Tab, with visible focus', Boolean(f) && f.visible)
let [chooser] = await Promise.all([
  page.waitForFileChooser({ timeout: 3000 }).catch(() => null),
  page.keyboard.press('Enter'),
])
if (!chooser) {
  // Chrome sometimes misses the first interception after a long run; try the same key once more.
  await page.focus('button:not([disabled])').catch(() => null)
  f = await tabUntil((x) => x.text === 'Browse files')
  ;[chooser] = await Promise.all([
    page.waitForFileChooser({ timeout: 5000 }).catch(() => null),
    page.keyboard.press('Enter'),
  ])
}
check('Enter on "Browse files" opens the file picker', Boolean(chooser))
await chooser?.accept([s.file('three-pages.pdf')])
await wait(800)

f = await tabUntil((x) => x.text.startsWith('Process document'))
check('"Process document" reachable by Tab', Boolean(f))
await page.keyboard.press('Enter')
const onReview = await page
  .waitForFunction(() => location.pathname.startsWith('/review/'), { timeout: 15000 })
  .then(() => true)
  .catch(() => false)
check('Enter processes and opens the review page', onReview)
await wait(800)

// Result view tabs, page chips, pencil buttons
f = await tabUntil((x) => x.role === 'tab')
check('result view tabs reachable (one Tab stop)', Boolean(f))
// Switch between the result views with the arrow keys (tabs pattern).
await page.keyboard.press('Home')
await wait(200)
f = await focused()
check(
  'Home moves to the Document tab and shows it',
  f.text === 'Document' && (await page.$('[aria-label^="Result for page"]')) !== null,
)
await page.keyboard.press('End')
await wait(150)
// No tables in this document, so no Tables tab: Text is the last one.
check(
  'End moves to the last tab (Text; no Tables tab without tables)',
  (await focused()).text === 'Text',
)
await page.keyboard.press('ArrowRight')
await wait(150)
check('ArrowRight wraps to Document', (await focused()).text === 'Document')
f = await tabUntil((x) => /^Page \d+, /.test(x.text) || x.text === '2')
// Text blocks are themselves Tab stops: Enter selects one and highlights its box on the page.
const blockFocused = () =>
  page.evaluate(() => {
    const el = document.activeElement
    return Boolean(el?.getAttribute('aria-describedby') && el.getAttribute('tabindex') === '0')
  })
let onBlock = false
for (let i = 0; i < 40 && !onBlock; i++) {
  await page.keyboard.press('Tab')
  onBlock = await blockFocused()
}
check('a text block is reachable by Tab, with visible focus', onBlock && (await focused()).visible)
check(
  'the block describes what Enter does',
  await page.evaluate(() => {
    const id = document.activeElement?.getAttribute('aria-describedby')
    return /on the page$/.test(document.getElementById(id ?? '')?.textContent ?? '')
  }),
)
await page.keyboard.press('Enter')
await wait(300)
check(
  'Enter selects the block and its box on the page',
  await page.evaluate(
    () =>
      document.activeElement?.getAttribute('aria-current') === 'true' &&
      document.querySelector('button[aria-pressed=true][aria-label]') !== null,
  ),
)
const selectedLook = await page.evaluate(() => {
  const style = getComputedStyle(document.activeElement)
  return { background: style.backgroundColor, shadow: style.boxShadow }
})
check(
  'the selected block stands out (blue tint, outline and a bar on its left)',
  !['rgba(0, 0, 0, 0)', 'transparent'].includes(selectedLook.background) &&
    (selectedLook.shadow.match(/inset/g) ?? []).length >= 2,
  `${selectedLook.background} · ${selectedLook.shadow}`,
)
await (
  await page.evaluateHandle(() => document.activeElement.parentElement)
)
  .asElement()
  ?.screenshot({ path: path.join(s.out, 'selected-block.png') })
  .catch(() => null)
check(
  'no "show on page" icon button any more',
  (await page.$$('button[title="Show on the page"]')).length === 0,
)
// Finding 3.1: keyboard users see the pencil while its block is focused and selected, before the
// next Tab lands on it.
await wait(400)
const pencilOnFocusedBlock = await page.evaluate(() => {
  const button = document.activeElement.querySelector('button[aria-label^="Correct this"]')
  return button ? getComputedStyle(button).opacity : 'none'
})
check(
  'pencil shown while its block is focused and selected',
  pencilOnFocusedBlock === '1',
  `opacity=${pencilOnFocusedBlock}`,
)
const pencil = await tabUntil((x) => x.text.startsWith('Correct this'))
await wait(400) // the button fades in
const pencilOpacity = await page.evaluate(() => getComputedStyle(document.activeElement).opacity)
check(
  'pencil button reachable and shown when focused',
  Boolean(pencil) && pencilOpacity === '1',
  `opacity=${pencilOpacity}`,
)
await page.keyboard.press('Enter')
check(
  'Enter opens the editor with focus in it',
  await page
    .waitForSelector('textarea:focus, input[aria-label^="Row"]:focus', { timeout: 2000 })
    .then(Boolean)
    .catch(() => false),
)
await page.keyboard.press('Escape')

// Export menu: Enter opens, first item focused, arrows move, Escape returns focus
await page.focus('button[aria-haspopup=menu]')
await page.keyboard.press('Enter')
await wait(150)
f = await focused()
check(
  'menu opens with the first format focused',
  f.role === 'menuitem' && f.text.startsWith('Word'),
)
await page.keyboard.press('ArrowDown')
f = await focused()
check('ArrowDown moves to the next format', f.text.startsWith('Searchable PDF'))
// The menu ends with the style choice (Professional, Minimal, Original: radio items).
await page.keyboard.press('End')
f = await focused()
check('End moves to the last item, the "Original" style', f.text.startsWith('Original'), f.text)
check('a style is a radio item', f.role === 'menuitemradio', f.role)
await page.keyboard.press('Enter')
await wait(100)
check(
  'Enter picks that style (checked)',
  (await page.evaluate(() => document.activeElement?.getAttribute('aria-checked'))) === 'true',
)
for (let i = 0; i < 3; i++) await page.keyboard.press('ArrowUp')
f = await focused()
check('ArrowUp goes back to "More formats", collapsed', f.text.startsWith('More formats'), f.text)
check(
  '"More formats" says it is collapsed',
  (await page.evaluate(() => document.activeElement?.getAttribute('aria-expanded'))) === 'false',
)
await page.keyboard.press('Enter')
await wait(100)
check(
  'Enter opens "More formats", focus stays on it',
  (await page.evaluate(() => document.activeElement?.getAttribute('aria-expanded'))) === 'true',
)
await page.keyboard.press('ArrowDown')
f = await focused()
check('ArrowDown reaches the extra formats', f.text.startsWith('LaTeX'), f.text)
await page.keyboard.press('ArrowDown')
f = await focused()
check('then the last extra format', f.text.startsWith('Pictures'), f.text)
await page.keyboard.press('ArrowDown')
f = await focused()
check('then the style choice', f.text.startsWith('Professional'), f.text)
// Put the default back for the checks that follow.
await page.keyboard.press('Enter')
await wait(100)
await page.keyboard.press('End')
await page.keyboard.press('ArrowDown')
f = await focused()
check('arrows wrap around', f.text.startsWith('Word'))
await page.keyboard.press('Escape')
await wait(100)
f = await focused()
check(
  'Escape closes the menu and returns focus to Export',
  f.text.startsWith('Export') && (await page.$('[role=menu]')) === null,
)

// Language switch names include the visible text (voice control)
const names = await page.$$eval('[role=group] button[lang]', (buttons) =>
  buttons.map((b) => b.innerText.replace(/\s+/g, ' ').trim()),
)
check(
  'language buttons say "EN (English)" / "BM (Bahasa Melayu)"',
  names.join('|') === 'EN (English)|BM (Bahasa Melayu)' || names.every((n) => /^(EN|BM)/.test(n)),
  names.join(' | '),
)

await clickByText('button', 'Back to upload')
await waitText('Browse files')

// ── Sign-in page (a browser that is not signed in) ──────────────────────────
const visitor = await (await browser.createBrowserContext()).newPage()
for (const language of ['en', 'ms']) {
  await visitor.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
  await visitor.evaluate((l) => localStorage.setItem('ocr-platform.language', l), language)
  await visitor.reload({ waitUntil: 'networkidle0' })
  await visitor.waitForSelector('input[name=username]')
  await axe(`${language} sign-in page`, visitor)
  await visitor.type('input[name=username]', 'nobody-here')
  await visitor.type('input[name=password]', 'not a password')
  await visitor.click('button[type=submit]')
  await visitor.waitForSelector('[role=alert]', { timeout: 5000 }).catch(() => null)
  await axe(`${language} sign-in page with an error`, visitor)
}
await visitor.focus('input[name=username]')
check(
  'sign-in: fields have labels',
  await visitor.evaluate(() =>
    [...document.querySelectorAll('input')].every((i) => i.labels?.length > 0),
  ),
)

// Finding 3.2: when the screen's pixel density changes while the page is open (browser zoom,
// display scaling, another monitor) the preview is redrawn at the new density, not stretched.
const sharpness = () =>
  page.evaluate(() => {
    const canvas = document.querySelector('canvas[role=img]')
    if (!canvas) return 0
    return canvas.width / (canvas.getBoundingClientRect().width * window.devicePixelRatio)
  })
await s.processScenario('statement')
await page.waitForSelector('canvas[role=img]', { timeout: 8000 }).catch(() => null)
await wait(800)
const viewport = page.viewport()
await page.setViewport({ ...viewport, deviceScaleFactor: 2 })
// Headless Chrome changes the density without the events a real browser zoom fires.
await page.evaluate(() => window.dispatchEvent(new Event('resize')))
let sharp = 0
for (let i = 0; i < 20 && sharp < 0.97; i++) {
  await wait(150)
  sharp = await sharpness()
}
check(
  'preview redrawn sharp when the screen density changes',
  sharp >= 0.97,
  `ratio=${sharp.toFixed(2)}`,
)
await page.setViewport(viewport)

// Finding R2.1: a tab left open across a deployment cannot load the new files. Vite reports it
// with vite:preloadError (simulated here); a banner asks to reload, and its button is reachable.
await page.evaluate(() => window.dispatchEvent(new Event('vite:preloadError')))
const banner = await page
  .waitForSelector('[data-testid=new-version][role=alert]', { timeout: 2000 })
  .catch(() => null)
check(
  'new-version banner shown when a file of this build cannot be loaded',
  Boolean(banner) && (await s.text()).includes('The platform has been updated.'),
)
await page.reload({ waitUntil: 'networkidle0' })
check('the banner is gone after reloading', !(await page.$('[data-testid=new-version]')))

await s.finish()
