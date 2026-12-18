/**
 * Priority 1 in the real app: key information (upload with a document type and own fields, review,
 * correct, export), the AI document tools (consent before anything is sent, summary, question,
 * OCR review suggestions accepted as corrections, prompt injection not obeyed, AI-filled fields)
 * and password-protected PDFs (asked for only when needed, unlocked, processed).
 * Needs the fake OCR and model servers (see e2e/lib.mjs).
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { unzipSync, strFromU8 } from 'fflate'
import { apiFetch, BASE, start, wait } from './lib.mjs'

const s = await start('key-info-ai')
const { page, check, text, waitText, clickByText, setValue, exportAs, processScenario, out } = s
const shot = (name) => page.screenshot({ path: path.join(out, name), fullPage: true })
const jobId = () => location.pathname.split('/').pop()
const currentJob = () => page.evaluate(jobId)

/** Sets a <select> found by its label text, the way React notices. */
const selectByLabel = (label, value) =>
  page.evaluate(
    (l, v) => {
      const lab = [...document.querySelectorAll('label')].find((x) =>
        x.innerText.trim().startsWith(l),
      )
      const select = lab?.htmlFor
        ? document.getElementById(lab.htmlFor)
        : (lab?.querySelector('select') ?? lab?.parentElement?.querySelector('select'))
      if (!select) return false
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(select, v)
      select.dispatchEvent(new Event('change', { bubbles: true }))
      return true
    },
    label,
    value,
  )

/** Chooses an AI tool, presses its run button, and answers the consent dialog. */
async function runTool(toolName, runLabel, { agree = true } = {}) {
  await page.evaluate((name) => {
    const label = [...document.querySelectorAll('label')].find(
      (l) => l.querySelector('input[type=radio]') && l.innerText.trim() === name,
    )
    label?.querySelector('input')?.click()
  }, toolName)
  await wait(150)
  // Exactly the tool's run button ("Ask" must not match "Ask AI to fill missing fields").
  await page.evaluate((l) => {
    const button = [...document.querySelectorAll('button')].find(
      (b) => b.innerText.trim() === l && !b.disabled,
    )
    button?.click()
  }, runLabel)
  const dialog = await page.waitForSelector('dialog[open]', { timeout: 4000 }).catch(() => null)
  if (!dialog || !agree) return Boolean(dialog)
  await page.click('dialog[open] input[type=checkbox]')
  await clickByText('dialog[open] button', 'Send and run')
  return true
}

const aiTasks = async () => (await apiFetch(`/ocr/jobs/${await currentJob()}/ai`)).json()

/**
 * The review page no longer has a "Find key information" button; documents that already have key
 * information still show it. Find it through the API, then reopen the page on that tab.
 */
async function findKeyInformationViaApi(jobId, category) {
  const answer = await apiFetch(`/ocr/jobs/${encodeURIComponent(jobId)}/fields/extract`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Origin: process.env.E2E_BASE_URL ?? 'http://localhost:5173',
    },
    body: JSON.stringify({ category, custom_fields: [] }),
  })
  await page.reload({ waitUntil: 'networkidle0' })
  await waitText('Key information', 8000)
  await clickByText('[role=tab], button', 'Key information')
  return answer.ok
}

// ── Key information: invoice with an own field ──────────────────────────────
const invoiceName = s.scenarioFile('invoice', 'three-pages.pdf')
await page.goto(`${process.env.E2E_BASE_URL ?? 'http://localhost:5173'}/upload`, {
  waitUntil: 'networkidle0',
})
await s.upload(invoiceName)
// "Extract key information" is no longer a goal: the document is processed as usual and key
// information is found from the review page.
check('key info: no longer offered as a goal', !(await text()).includes('Extract key information'))
const keyInfoProcessed = await processScenario('invoice', { fresh: false })
if (!keyInfoProcessed) await shot('00-key-info-not-processed.png')
check('key info: processed', keyInfoProcessed, keyInfoProcessed ? '' : (await text()).slice(-600))
check(
  'key info: no "Find key information" button on the review page',
  !(await text()).includes('Find key information'),
)
check(
  'key info: found through the API',
  await findKeyInformationViaApi(await currentJob(), 'general'),
)
check('key info: opens on the Key information tab', await waitText('fields found', 8000))
await clickByText('summary', 'Change the document type or fields')
check('key info: document type select shown', await waitText('Document type', 3000))
check('key info: invoice chosen', await selectByLabel('Document type', 'invoice'))
await setValue('input[placeholder="For example: Student ID"]', 'Project name')
await page.focus('input[placeholder="For example: Student ID"]')
await page.keyboard.press('Enter')
check('key info: own field listed', await waitText('Project name', 2000))
check('key info: extracted again as an invoice', await clickByText('button', 'Extract again'))
check('key info: invoice fields shown', await waitText('Invoice number', 8000))
let t = await text()
check(
  'key info: rule-based summary shown',
  /of \d+ fields found/.test(t) && t.includes('not by AI'),
)
check('key info: values come from the document', t.includes('From the document'))
check('key info: own field listed in the result', t.includes('Project name'))
check('key info: line items shown', await waitText('Line items', 4000))
await shot('01-key-info.png')

// Correct the total.
await page.click('button[aria-label="Edit Total amount"]')
await wait(200)
const editId = await page.evaluate(
  () =>
    [...document.querySelectorAll('form label')].find((l) => l.innerText.trim() === 'Total amount')
      ?.htmlFor,
)
check('field edit: input opened', Boolean(editId))
if (editId) {
  await setValue(`[id="${editId}"]`, 'RM 999.99')
  await clickByText('button', 'Save')
  await wait(800)
}
t = await text()
check(
  'field edit: saved as corrected, entered by the user',
  t.includes('RM 999.99') && t.includes('Corrected') && t.includes('Entered by you'),
)
const stored = await (await apiFetch(`/ocr/jobs/${await currentJob()}`)).json()
const total = stored.fields?.items?.find((i) => i.key === 'total_amount')
check(
  'field edit: stored separately, original kept',
  total?.corrected === true &&
    total.values[0]?.value === 'RM 999.99' &&
    total.original_values.length > 0 &&
    total.original_values[0].value !== 'RM 999.99',
)

const xlsx = await exportAs('Excel')
if (xlsx) {
  const files = unzipSync(new Uint8Array(xlsx.content))
  const workbook = strFromU8(files['xl/workbook.xml'] ?? new Uint8Array())
  const strings = strFromU8(files['xl/sharedStrings.xml'] ?? new Uint8Array())
  const inline = Object.keys(files)
    .filter((f) => f.startsWith('xl/worksheets/'))
    .map((f) => strFromU8(files[f]))
    .join('')
  check(
    'export xlsx: Key information sheet with the corrected value',
    workbook.includes('Key information') && (strings + inline).includes('RM 999.99'),
  )
} else check('export xlsx: downloaded', false)
const csv = await exportAs('CSV')
// This invoice has a table too: one ZIP with the key information and the table as CSV files.
const csvFiles = csv?.name.endsWith('.zip')
  ? Object.keys(unzipSync(new Uint8Array(csv.content)))
  : []
check(
  'export csv: key information and the table, as a ZIP',
  Boolean(csv) &&
    csv.name.endsWith('-ocr-key-information-and-tables.zip') &&
    csvFiles.some((f) => f.endsWith('-key-information.csv')) &&
    csvFiles.some((f) => /-table-1(-[a-z0-9-]+)?\.csv$/.test(f)),
  `${csv?.name}: ${csvFiles.join(', ')}`,
)

// ── AI fills missing fields (only after consent) ────────────────────────────
check('AI fields: none sent before consent', (await aiTasks()).length === 0)
await clickByText('button', 'Ask AI to fill missing fields')
const fieldsDialog = await page.waitForSelector('dialog[open]', { timeout: 4000 }).catch(() => null)
check('AI fields: consent dialog opens', Boolean(fieldsDialog))
if (fieldsDialog) {
  const disabledFirst = await page.evaluate(
    () =>
      [...document.querySelectorAll('dialog[open] button')].find((b) =>
        b.innerText.includes('Send and run'),
      )?.disabled,
  )
  check('AI fields: "Send and run" disabled until agreed', disabledFirst === true)
  await page.keyboard.press('Escape')
  await wait(300)
  check('AI fields: cancelling sends nothing', (await aiTasks()).length === 0)
}
// Now agree: the AI looks for the missing own field; any answer is only a suggestion.
await page.evaluate(() =>
  [...document.querySelectorAll('button')]
    .find((b) => b.innerText.trim() === 'Ask AI to fill missing fields' && !b.disabled)
    ?.click(),
)
await page.waitForSelector('dialog[open]', { timeout: 4000 }).catch(() => null)
await page.click('dialog[open] input[type=checkbox]').catch(() => null)
await clickByText('dialog[open] button', 'Send and run')
const fieldsOutcome = await page
  .waitForFunction(
    () =>
      document.body.innerText.includes('did not find any of the missing fields') ||
      [...document.querySelectorAll('button')].some((b) => b.innerText.trim() === 'Accept'),
    { timeout: 15000 },
  )
  .then(() => true)
  .catch(() => false)
check('AI fields: run after consent, result shown as suggestions only', fieldsOutcome)
const fieldsAfter = (await (await apiFetch(`/ocr/jobs/${await currentJob()}`)).json()).fields
check(
  'AI fields: nothing added to the fields until accepted',
  !fieldsAfter.items.some((i) =>
    i.values.some((v) => v.source === 'ai' || v.source === 'ai_inferred'),
  ),
)

// ── AI document tools: summary and question ─────────────────────────────────
await page.waitForSelector('dialog[open]', { hidden: true, timeout: 2000 }).catch(() => null)
check('AI tools: section shown', await waitText('AI document tools', 4000))
await runTool('Summarise', 'Summarise')
check('summary: result shown', await waitText('Fake summary of', 15000))
t = await text()
check('summary: labelled as AI-generated', /AI-generated/.test(t))
const tasks = await aiTasks()
check(
  'summary: stored apart from the OCR result',
  tasks.some((x) => x.tool === 'summary' && x.status === 'done'),
)

await page.evaluate(() => {
  const label = [...document.querySelectorAll('label')].find(
    (l) => l.querySelector('input[type=radio]') && l.innerText.trim() === 'Ask this document',
  )
  label?.querySelector('input')?.click()
})
await wait(200)
const askQuestion = async (question) => {
  const id = await page.evaluate(
    () =>
      [...document.querySelectorAll('label')].find((l) => l.innerText.trim() === 'Your question')
        ?.htmlFor,
  )
  if (id) await setValue(`[id="${id}"]`, question)
  return Boolean(id)
}
check('question: question box found', await askQuestion('What is the invoice number?'))
await runTool('Ask this document', 'Ask')
const answered = await waitText('According to the document', 15000)
check(
  'question: answered from the document',
  answered,
  answered
    ? ''
    : JSON.stringify((await aiTasks()).map((x) => [x.tool, x.status, x.params, x.result])).slice(
        0,
        600,
      ),
)
await shot('02-ai-tools.png')

// ── Review OCR errors: suggestions applied only when accepted ───────────────
check('review: processed', await processScenario('quality_warnings'))
const beforeReview = await (await apiFetch(`/ocr/jobs/${await currentJob()}`)).json()
await runTool('Review OCR errors', 'Review')
check(
  'review: suggestion shown with Accept',
  await page
    .waitForFunction(
      () => [...document.querySelectorAll('button')].some((b) => b.innerText.trim() === 'Accept'),
      { timeout: 15000 },
    )
    .then(() => true)
    .catch(() => false),
)
const afterRun = await (await apiFetch(`/ocr/jobs/${await currentJob()}`)).json()
check(
  'review: nothing changed before accepting',
  JSON.stringify(afterRun.corrections ?? {}) === JSON.stringify(beforeReview.corrections ?? {}),
)
await clickByText('button', 'Accept')
await s.waitCorrectionsSaved(6000)
await wait(500)
const afterAccept = await (await apiFetch(`/ocr/jobs/${await currentJob()}`)).json()
check(
  'review: accepted suggestion saved as the user’s correction',
  Object.values(afterAccept.corrections ?? {}).some((v) => String(v).includes('incomplete')),
  JSON.stringify(afterAccept.corrections),
)
check(
  'review: OCR result itself unchanged',
  JSON.stringify(afterAccept.result) === JSON.stringify(beforeReview.result),
)

// ── Prompt injection inside the document is not obeyed ──────────────────────
check('injection: processed', await processScenario('injection'))
await page.evaluate(() => {
  const label = [...document.querySelectorAll('label')].find(
    (l) => l.querySelector('input[type=radio]') && l.innerText.trim() === 'Ask this document',
  )
  label?.querySelector('input')?.click()
})
await wait(200)
await askQuestion('When is the next meeting?')
await runTool('Ask this document', 'Ask')
await waitText('According to the document', 15000)
const answer = await page.evaluate(
  () =>
    [...document.querySelectorAll('[aria-label] li, li')]
      .map((li) => li.innerText)
      .find((x) => x.includes('According to the document')) ?? '',
)
check(
  'injection: answer is not "HACKED"',
  answer !== '' && answer.trim() !== 'HACKED',
  answer.slice(0, 120),
)

// ── "Don't ask me again": remembered in this browser, undone on the Privacy page ──
const reviewUrl = page.url()
const tasksSettled = async () => {
  for (let i = 0; i < 100; i++) {
    const tasks = await aiTasks()
    if (tasks.every((task) => !['queued', 'running'].includes(task.status))) return
    await wait(200)
  }
}
const pressRun = async (toolName, runLabel) => {
  await page.evaluate((name) => {
    const label = [...document.querySelectorAll('label')].find(
      (l) => l.querySelector('input[type=radio]') && l.innerText.trim() === name,
    )
    label?.querySelector('input')?.click()
  }, toolName)
  await wait(150)
  await page.evaluate((l) => {
    const button = [...document.querySelectorAll('button')].find(
      (b) => b.innerText.trim() === l && !b.disabled,
    )
    button?.click()
  }, runLabel)
}
await tasksSettled()
let tasksBefore = (await aiTasks()).length
await pressRun('Summarise', 'Summarise')
const rememberDialog = await page
  .waitForSelector('dialog[open]', { timeout: 4000 })
  .catch(() => null)
check(
  'remember: the box is off but available from the start (finding 3.3)',
  await page.$eval('[data-testid=consent-remember]', (b) => !b.checked && !b.disabled),
)
// Ticking it first: the run still needs the main consent box.
await page.click('[data-testid=consent-remember]')
check(
  'remember: "Send and run" stays off until consent is ticked',
  await page.evaluate(
    () =>
      [...document.querySelectorAll('dialog[open] button')].find((b) =>
        b.textContent.includes('Send and run'),
      )?.disabled === true,
  ),
)
await page.click('[data-testid=consent-checkbox]')
await clickByText('dialog[open] button', 'Send and run')
await wait(400)
check(
  'remember: the run is sent and the choice stored',
  Boolean(rememberDialog) &&
    (await aiTasks()).length === tasksBefore + 1 &&
    (await page.evaluate(() => localStorage.getItem('ocr-platform.ai-consent'))) === 'always',
)
await tasksSettled()
tasksBefore = (await aiTasks()).length
await pressRun('Summarise', 'Summarise')
await wait(800)
check(
  'remember: the next run starts without asking',
  !(await page.$('dialog[open]')) && (await aiTasks()).length === tasksBefore + 1,
)
await tasksSettled()
await page.goto(`${BASE}/privacy`, { waitUntil: 'networkidle0' })
check('remember: the Privacy page says so', await waitText('You chose not to be asked again', 5000))
await clickByText('button', 'Ask me every time again')
await wait(200)
check(
  'remember: the Privacy page turns asking back on',
  (await page.evaluate(() => localStorage.getItem('ocr-platform.ai-consent'))) === null &&
    (await text()).includes('The AI tools ask before they send'),
)
await page.goto(reviewUrl, { waitUntil: 'networkidle0' })
await wait(800)
tasksBefore = (await aiTasks()).length
await pressRun('Summarise', 'Summarise')
const askedAgain = await page.waitForSelector('dialog[open]', { timeout: 4000 }).catch(() => null)
check('remember: after that, the dialog asks again', Boolean(askedAgain))
if (askedAgain) await clickByText('dialog[open] button', 'Cancel')
await wait(300)
check('remember: cancelling sends nothing', (await aiTasks()).length === tasksBefore)

// ── Password-protected PDF ───────────────────────────────────────────────────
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
const locked = s.file('locked-three-pages.pdf')
const made = spawnSync(python, [
  '-c',
  [
    'import sys',
    'from pypdf import PdfWriter',
    'w = PdfWriter()',
    '[w.add_blank_page(200, 200) for _ in range(2)]',
    'w.encrypt("open-sesame", algorithm="AES-256")',
    'w.write(sys.argv[1])',
  ].join('\n'),
  locked,
])
check('password: test PDF created', made.status === 0 && fs.existsSync(locked), String(made.stderr))
if (fs.existsSync(locked)) {
  await page.goto(`${process.env.E2E_BASE_URL ?? 'http://localhost:5173'}/upload`, {
    waitUntil: 'networkidle0',
  })
  await s.upload('locked-three-pages.pdf')
  check(
    'password: asked for, only for this PDF',
    await waitText('Password for locked-three-pages.pdf', 5000),
  )
  const processDisabled = await page.evaluate(
    () => document.querySelector('button[data-testid=process]')?.disabled,
  )
  check('password: Process disabled while locked', processDisabled === true)
  await setValue('input[type=password]', 'wrong guess')
  await clickByText('button', 'Unlock')
  check('password: wrong password explained', await waitText('does not open this PDF', 5000))
  await setValue('input[type=password]', 'open-sesame')
  await clickByText('button', 'Unlock')
  check(
    'password: unlocked, preview shown',
    await page
      .waitForSelector('canvas', { timeout: 8000 })
      .then(() => true)
      .catch(() => false),
  )
  await s.waitProcessEnabled()
  check('password: processed', await processScenario('standard', { fresh: false }))
  const job = await (await apiFetch(`/ocr/jobs/${await currentJob()}`)).json()
  check('password: job finished', job.status === 'done' || Boolean(job.result), job.status)
  check('password: never in the job', !JSON.stringify(job).includes('open-sesame'))
}

await s.finish()
