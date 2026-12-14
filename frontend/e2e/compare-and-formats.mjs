/**
 * Priority 2 in the real app: the "More formats" exports (LaTeX, AI knowledge base, pictures ZIP),
 * the picture options at upload reaching the backend, form checkboxes corrected and kept after a
 * reload. (The Compare documents page was removed on 14 Dec 2026.) Needs the fake OCR and model servers (see e2e/lib.mjs).
 */
import path from 'node:path'
import { apiFetch, BASE, start, wait } from './lib.mjs'

const s = await start('compare-and-formats')
const { page, check, text, waitText, clickByText, exportAs, menuItems, processScenario, out } = s
const shot = (name) => page.screenshot({ path: path.join(out, name), fullPage: true })
const currentJob = () => page.evaluate(() => location.pathname.split('/').pop())
const job = async (id) => (await apiFetch(`/ocr/jobs/${id}`)).json()

/** Waits until the Process button is enabled (the preview reads the file first). */
const enabledProcess = () =>
  page
    .waitForFunction(
      () => document.querySelector('button.w-full[class*="from-brand-300"]')?.disabled === false,
      { timeout: 10000 },
    )
    .catch(() => null)

// ── Picture options at upload ───────────────────────────────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
const picturesName = s.scenarioFile('pictures', 'three-pages.pdf')
await s.upload(picturesName)
await s.waitProcessEnabled()
const panel = await page.$('[data-testid=picture-options]')
check('picture options: offered at upload', Boolean(panel))
check(
  'picture options: collapsed, both unticked',
  await page.evaluate(() => {
    const details = document.querySelector('[data-testid=picture-options]')
    const boxes = [...(details?.querySelectorAll('input[type=checkbox]') ?? [])]
    return Boolean(details) && !details.open && boxes.length === 2 && boxes.every((b) => !b.checked)
  }),
)
// Keyboard: the disclosure opens with Enter, the boxes tick with Space.
await page.focus('[data-testid=picture-options] summary')
await page.keyboard.press('Enter')
await wait(100)
await page.focus('[data-option=extract_pictures]')
await page.keyboard.press('Space')
await page.focus('[data-option=describe_pictures]')
await page.keyboard.press('Space')
check(
  'picture options: ticked from the keyboard, with labels',
  await page.evaluate(() =>
    ['extract_pictures', 'describe_pictures'].every((key) => {
      const box = document.querySelector(`[data-option=${key}]`)
      return box?.checked && box.labels?.[0]?.innerText.trim().length > 0
    }),
  ),
)
await enabledProcess()
check('pictures: processed', await processScenario('pictures', { fresh: false }))
const picturesJob = await currentJob()
const stored = await job(picturesJob)
check(
  'picture options: reached the backend (crops and descriptions on for "Just the text")',
  stored.options?.include_crops === true && stored.options?.describe_pictures === true,
  JSON.stringify(stored.options),
)

// ── More formats ────────────────────────────────────────────────────────────
await page.click('button[aria-haspopup=menu]')
await page.waitForSelector('[role=menu]')
check(
  'export menu: "More formats" collapsed by default',
  await page.evaluate(
    () =>
      document.querySelector('[data-testid=more-formats]')?.getAttribute('aria-expanded') ===
        'false' &&
      ![...document.querySelectorAll('[role=menuitem]')].some((b) =>
        b.innerText.startsWith('LaTeX'),
      ),
  ),
)
await page.keyboard.press('Escape')
await wait(150)
const items = await menuItems()
const labels = items.map((i) => i.label)
check(
  'export menu: the eight formats, then LaTeX, AI knowledge base and Pictures',
  labels.length === 11 &&
    labels[0].startsWith('Word') &&
    labels[8] === 'LaTeX (.tex)' &&
    labels[9] === 'AI knowledge base (.jsonl)' &&
    labels[10] === 'Pictures (.zip)',
  JSON.stringify(labels),
)

/**
 * Downloads one format and returns the file. Waits first, so the previous download has settled
 * (Chrome may touch a finished file once more, which `exportAs` would take for the new one).
 */
async function download(label) {
  await wait(1500)
  return exportAs(label)
}

const tex = await download('LaTeX')
const texText = tex ? tex.content.toString('utf8') : ''
check(
  'LaTeX: downloaded as a standalone .tex file',
  Boolean(tex) &&
    tex.name.endsWith('-ocr.tex') &&
    texText.includes('\\documentclass') &&
    texText.includes('\\begin{document}') &&
    texText.includes('\\end{document}'),
  tex?.name,
)
const jsonl = await download('AI knowledge base')
const records = jsonl
  ? jsonl.content
      .toString('utf8')
      .split('\n')
      .filter(Boolean)
      .map((line) => {
        try {
          return JSON.parse(line)
        } catch {
          return null
        }
      })
  : []
check(
  'knowledge base: one JSON record per line, document first, then chunks',
  Boolean(jsonl) &&
    jsonl.name.endsWith('-ocr-knowledge-base.jsonl') &&
    records.length > 1 &&
    records.every(Boolean) &&
    records[0].record === 'document' &&
    records.slice(1).every((r) => r.record === 'chunk' && typeof r.text === 'string'),
  `${jsonl?.name} ${records.length}`,
)
check(
  'knowledge base: no owner or user ids',
  !/"(owner|user_id)"/.test(jsonl?.content.toString('utf8') ?? ''),
)
const pictures = await download('Pictures')
check(
  'pictures: downloaded as a ZIP',
  Boolean(pictures) &&
    pictures.name.endsWith('-ocr-images.zip') &&
    pictures.content.subarray(0, 2).toString('latin1') === 'PK',
  pictures?.name,
)
await shot('01-more-formats.png')

// ── ZIP of several documents: the new formats are offered ────────────────────
await page.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
const zipFormats = await page.$$eval('[data-testid=zip-export] select option', (options) =>
  options.map((o) => o.value),
)
check(
  'ZIP export: LaTeX, knowledge base and pictures offered',
  ['tex', 'jsonl', 'images'].every((f) => zipFormats.includes(f)),
  zipFormats.join(','),
)

/**
 * The review page no longer has a "Find key information" button; documents that already have key
 * information still show it. Find it through the API, then reopen the page on that tab.
 */
async function findKeyInformationViaApi(jobId, category) {
  const answer = await apiFetch(`/ocr/jobs/${encodeURIComponent(jobId)}/fields/extract`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Origin: BASE },
    body: JSON.stringify({ category, custom_fields: [] }),
  })
  await page.reload({ waitUntil: 'networkidle0' })
  await waitText('Key information', 8000)
  await clickByText('[role=tab], button', 'Key information')
  return answer.ok
}

// ── Form checkboxes: toggle one, reload, still toggled ──────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await s.upload(s.scenarioFile('checkbox_form', 'three-pages.pdf'))
await enabledProcess()
check('checkboxes: processed', await processScenario('checkbox_form', { fresh: false }))
const formJob = await currentJob()
check(
  'checkboxes: key information found through the API',
  await findKeyInformationViaApi(formJob, 'application_form'),
)
check('checkboxes: section shown', await waitText('Checkboxes', 8000))
let t = await text()
check(
  'checkboxes: the note says a tick may be missing',
  t.includes('A tick the OCR could not read may be missing.'),
)
check(
  'form fields: shown read-only with the hint',
  t.includes('Form fields') && t.includes('extract again'),
)
const boxState = (label) =>
  page.evaluate((l) => {
    const item = [...document.querySelectorAll('[data-testid=checkbox-item]')].find(
      (li) => li.querySelector('label')?.innerText.trim() === l,
    )
    const input = item?.querySelector('input[type=checkbox]')
    return input
      ? {
          checked: input.checked,
          corrected: item.innerText.includes('Corrected'),
          id: item.dataset.checkbox,
        }
      : null
  }, label)
const before = await boxState('Female')
check('checkboxes: "Female" read as not ticked', before?.checked === false, JSON.stringify(before))
if (before) {
  await page.click(`[data-checkbox="${before.id}"] input[type=checkbox]`)
  await page
    .waitForFunction(
      (id) =>
        document.querySelector(`[data-checkbox="${id}"]`)?.innerText.includes('Corrected') &&
        !document.querySelector(`[data-checkbox="${id}"] input`)?.disabled,
      { timeout: 6000 },
      before.id,
    )
    .catch(() => null)
  const no = await boxState('No')
  if (no) {
    // A second correction must keep the first (PUT replaces the whole map).
    await page.click(`[data-checkbox="${no.id}"] input[type=checkbox]`)
    await page
      .waitForFunction(
        (id) => document.querySelector(`[data-checkbox="${id}"]`)?.innerText.includes('Corrected'),
        { timeout: 6000 },
        no.id,
      )
      .catch(() => null)
  }
  await page.reload({ waitUntil: 'networkidle0' })
  // A document processed with another goal reopens on its own view; Key information is a tab.
  await waitText('Key information', 8000)
  await clickByText('[role=tab], button', 'Key information')
  await waitText('Checkboxes', 8000)
  const after = await boxState('Female')
  check(
    'checkboxes: still ticked after a reload, marked Corrected',
    after?.checked && after.corrected,
    JSON.stringify(after),
  )
  const fields = (await job(formJob)).fields
  const female = fields?.checkboxes?.find((c) => c.id === before.id)
  check(
    'checkboxes: stored as a correction, original kept',
    female?.checked === true && female.corrected === true && female.original_checked === false,
    JSON.stringify(female),
  )
  if (no) {
    const noBox = fields?.checkboxes?.find((c) => c.id === no.id)
    check(
      'checkboxes: both corrections kept',
      noBox?.corrected === true && noBox.checked === !no.checked && female?.corrected === true,
    )
  }
}
await shot('02-checkboxes.png')

await s.finish()
