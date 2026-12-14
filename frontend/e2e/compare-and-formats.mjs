/**
 * Priority 2 in the real app: the "More formats" exports (LaTeX, AI knowledge base, pictures ZIP),
 * the picture options at upload reaching the backend, form checkboxes corrected and kept after a
 * reload, and comparing two documents (a changed number, an added line, the AI explanation only
 * after consent). Needs the fake OCR and model servers (see e2e/lib.mjs).
 */
import fs from 'node:fs'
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
await clickByText('label', 'Searchable PDF')
await wait(200)
check(
  'picture options: not offered for a searchable PDF',
  (await page.$('[data-testid=picture-options]')) === null,
)
await clickByText('label', 'Just the text')
await wait(200)
const panel = await page.$('[data-testid=picture-options]')
check('picture options: offered for "Just the text"', Boolean(panel))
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

// ── Form checkboxes: toggle one, reload, still toggled ──────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await s.upload(s.scenarioFile('checkbox_form', 'three-pages.pdf'))
await clickByText('label', 'Extract key information')
await enabledProcess()
check('checkboxes: processed', await processScenario('checkbox_form', { fresh: false }))
const formJob = await currentJob()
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

// ── Compare two documents ───────────────────────────────────────────────────
check(
  'compare: first document processed',
  await processScenario('standard', { goal: 'Editable document' }),
)
const firstJob = await currentJob()
fs.copyFileSync(s.file('three-pages.pdf'), s.file('notice-v2.pdf'))
check(
  'compare: second document processed',
  await processScenario('standard', { file: 'notice-v2.pdf' }),
)
const secondJob = await currentJob()
// The second version: a changed number and an added line (saved as the user's correction).
const second = await job(secondJob)
let key = null
let original = ''
for (const p of second.result.pages) {
  p.elements.forEach((element, index) => {
    if (!key && element.type === 'Text' && /\d/.test(element.text)) {
      key = `${p.page_number}:${index}`
      original = element.text
    }
  })
}
const changedNumber = original.match(/\d+/)?.[0] ?? '9'
const newNumber = String(Number(changedNumber) + 1)
const corrected = `${original.replace(changedNumber, newNumber)}\nLate opening on Fridays.`
const saved = await apiFetch(`/ocr/jobs/${secondJob}/corrections`, {
  method: 'PUT',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ corrections: { [key]: corrected } }),
})
check('compare: second version corrected', Boolean(key) && saved.ok, `${key} ${saved.status}`)

await page.goto(`${BASE}/documents`, { waitUntil: 'networkidle0' })
const link = await page.$(`a[href*="first=${firstJob}"]`)
check(
  'documents: "Compare with…" on a finished document',
  Boolean(link) && (await link.evaluate((a) => a.innerText)).includes('Compare with'),
)
await link?.click()
await page
  .waitForFunction(() => location.pathname === '/compare', { timeout: 5000 })
  .catch(() => null)
// The selects fill once the list of documents has loaded.
await page
  .waitForSelector(`select[name=second] option[value="${secondJob}"]`, { timeout: 5000 })
  .catch(() => null)
check(
  'compare: opened with the first document chosen',
  (await page.$eval('select[name=first]', (sel) => sel.value).catch(() => '')) === firstJob,
)
await page.select('select[name=second]', secondJob)
await clickByText('form button[type=submit]', 'Compare')
const done = await page
  .waitForSelector('[data-testid=compare-summary]', { timeout: 10000 })
  .then(() => true)
  .catch(() => false)
check('compare: result shown', done, done ? '' : (await text()).slice(-400))
t = await text()
check(
  'compare: summary counts',
  /Lines: \d+ added, \d+ removed, \d+ changed, \d+ unchanged/.test(t),
)
const added = await page.$$eval('[data-testid=change-added]', (els) => els.map((e) => e.innerText))
check(
  'compare: the added line, labelled "Added"',
  added.some((x) => x.includes('Late opening on Fridays.') && x.includes('Added')),
  JSON.stringify(added).slice(0, 300),
)
const changed = await page.$$eval('[data-testid=change-changed]', (els) =>
  els.map((e) => ({
    text: e.innerText,
    ins: [...e.querySelectorAll('ins')].map((i) => i.innerText),
    del: [...e.querySelectorAll('del')].map((d) => d.innerText),
  })),
)
check(
  'compare: the changed number marked with <ins>/<del> and labelled "Changed"',
  changed.some(
    (c) =>
      c.text.includes('Changed') &&
      c.ins.some((x) => x.includes(newNumber)) &&
      c.del.some((x) => x.includes(changedNumber)),
  ),
  JSON.stringify(changed).slice(0, 300),
)
check('compare: unchanged lines collapsed', /\d+ unchanged lines?/.test(t))
await clickByText('[role=tab]', 'Numbers')
await wait(200)
const numbers = await page
  .$$eval('[data-testid=number-changes] tbody tr', (rows) => rows.map((r) => r.innerText))
  .catch(() => [])
check(
  'compare: the changed number listed under Numbers',
  numbers.some((r) => r.includes(changedNumber) && r.includes(newNumber)),
  JSON.stringify(numbers),
)
// Tabs work from the keyboard.
await page.focus('[role=tab][aria-selected=true]')
await page.keyboard.press('ArrowRight')
check(
  'compare: arrow keys move between the tabs',
  await page.evaluate(
    () =>
      document.activeElement?.getAttribute('aria-selected') === 'true' &&
      document.activeElement?.innerText.startsWith('Dates'),
  ),
)
await shot('03-compare.png')

// ── AI explanation: consent first ───────────────────────────────────────────
const compareTasks = async () =>
  ((await (await apiFetch(`/ocr/jobs/${firstJob}/ai`)).json()) ?? []).filter(
    (task) => task.tool === 'compare',
  )
await page
  .waitForFunction(
    () =>
      [...document.querySelectorAll('button')].some(
        (b) => b.innerText.trim() === 'Explain the differences with AI' && !b.disabled,
      ),
    { timeout: 6000 },
  )
  .catch(() => null)
await clickByText('button', 'Explain the differences with AI')
const dialog = await page.waitForSelector('dialog[open]', { timeout: 4000 }).catch(() => null)
check('AI explain: consent dialog opens', Boolean(dialog))
if (dialog) {
  check(
    'AI explain: consent says both documents and the differences are sent',
    (await dialog.evaluate((d) => d.innerText)).includes(
      'the recognised text of both documents and the list of differences between them',
    ),
  )
  check(
    'AI explain: "Send and run" disabled until agreed',
    await page.evaluate(
      () =>
        [...document.querySelectorAll('dialog[open] button')].find((b) =>
          b.innerText.includes('Send and run'),
        )?.disabled === true,
    ),
  )
  await clickByText('dialog[open] button', 'Cancel')
  await wait(400)
  check('AI explain: cancelling sends nothing', (await compareTasks()).length === 0)
}
await clickByText('button', 'Explain the differences with AI')
await page.waitForSelector('dialog[open]', { timeout: 4000 }).catch(() => null)
await page.click('dialog[open] input[type=checkbox]').catch(() => null)
await clickByText('dialog[open] button', 'Send and run')
const explained = await page
  .waitForSelector('[data-testid=compare-explanation]', { timeout: 20000 })
  .then(() => true)
  .catch(() => false)
const tasks = await compareTasks()
check(
  'AI explain: run after consent, shown when done',
  explained,
  JSON.stringify(tasks.map((x) => [x.status, x.error_code])),
)
check(
  'AI explain: posted on the first document with the second as "other"',
  tasks.some((x) => x.params?.other === secondJob),
)
t = await text()
check('AI explain: labelled as AI-generated', /AI-generated/.test(t))
await shot('04-compare-ai.png')

// ── The same document twice is refused in the page ──────────────────────────
await page.goto(`${BASE}/compare?first=${firstJob}&second=${firstJob}`, {
  waitUntil: 'networkidle0',
})
check(
  'compare: the same document twice is explained',
  await waitText('Choose two different documents.', 4000),
)
check(
  'compare: Compare disabled for the same document',
  await page.evaluate(
    () => document.querySelector('form[data-testid=compare-form] button[type=submit]')?.disabled,
  ),
)
check(
  'compare: sidebar link',
  await page.evaluate(() =>
    [...document.querySelectorAll('nav a')].some((a) => a.getAttribute('href') === '/compare'),
  ),
)

await s.finish()
