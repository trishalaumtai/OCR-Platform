/**
 * English / Bahasa Melayu switching and the AI assistant. Run with `npm run e2e`.
 *
 * Adapts to the backend's assistant (GET /api/assistant/status): with a model server (the fake
 * Ollama from backend/tests/fakes, or a real one) it checks real answers, and when the assistant
 * is off or unreachable only the "unavailable" state. Unavailable/slow/error states are faked
 * with request interception.
 */
import path from 'node:path'
import { api, BASE, start, wait } from './lib.mjs'

const s = await start('language-assistant')
const { page, check, text, waitText, clickByText, setValue, upload, out } = s
const shot = (name) => page.screenshot({ path: path.join(out, name) })
const status = await api('/assistant/status')
const mode = !status.enabled ? 'disabled' : status.available ? 'live' : 'down'
// The fake model server (tests/fakes/ollama.py) answers with fixed sentences we can check.
const fakeModel = /^fake-model/.test(status.model ?? '')
console.log(`assistant mode: ${mode}${status.model ? ` (${status.model})` : ''}`)
check(
  'assistant status: mode is disabled or live, no mock flag',
  ['disabled', 'live'].includes(status.mode) && !('mock' in status),
  JSON.stringify(status),
)

// Record what the browser sends, and allow faking assistant responses.
const chatBodies = []
let override = null
const cors = { 'Access-Control-Allow-Origin': BASE, 'Access-Control-Allow-Credentials': 'true' }
await page.setRequestInterception(true)
page.on('request', (request) => {
  const url = new URL(request.url())
  if (url.pathname.endsWith('/assistant/chat') && request.method() === 'POST') {
    chatBodies.push(JSON.parse(request.postData()))
  }
  if (override && url.pathname.includes('/assistant/')) return override(request, url)
  return request.continue()
})

const lang = () => page.evaluate(() => document.documentElement.lang)
const storage = () =>
  page.evaluate(() => ({ local: { ...localStorage }, session: { ...sessionStorage } }))
const setLanguage = (code) => page.click(`[role=group] button[lang=${code}]`)
const bubbles = () =>
  page.evaluate(() =>
    [...document.querySelectorAll('[role=log] .whitespace-pre-wrap')].map((p) => p.innerText),
  )
async function ask(question, timeout = 120000) {
  const count = (await bubbles()).length
  await setValue('#assistant-panel textarea', question)
  await page.click('#assistant-panel button[type=submit]')
  await page
    .waitForFunction(
      (n) => document.querySelectorAll('[role=log] .whitespace-pre-wrap').length >= n + 2,
      { timeout },
      count,
    )
    .catch(() => null)
  return (await bubbles()).at(-1)
}

// ── Language: default, switch, persist ──────────────────────────────────────
await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle0' })
await page.evaluate(() => localStorage.clear())
await page.reload({ waitUntil: 'networkidle0' })
await waitText('Process document')
check(
  'default language is English',
  (await lang()) === 'en' && (await text()).includes('export it to Word, PDF, Excel and more'),
)
check(
  'EN selected in the switch',
  await page.$eval('button[lang=en]', (b) => b.getAttribute('aria-pressed') === 'true'),
)
await page.evaluate(() => (window.__noReload = true))
await setLanguage('ms')
await waitText('Proses dokumen', 5000)
let t = await text()
check(
  'switch to BM updates the interface',
  t.includes('Proses dokumen') && t.includes('Dokumen baharu'),
)
check(
  'no goal choice on the upload page',
  !['Dokumen boleh disunting', 'Teks sahaja', 'PDF boleh dicari', 'Jadual ke hamparan'].some((g) =>
    t.includes(g),
  ),
)
check('switch needs no page reload', await page.evaluate(() => window.__noReload === true))
check('<html lang> follows', (await lang()) === 'ms')
check(
  'tab title follows (finding R2.5)',
  (await page.title()) === 'Platform OCR',
  await page.title(),
)
check(
  'header status translated, no OCR-service warning',
  t.includes('Pelayan bersambung') && !t.includes('Perkhidmatan OCR tidak tersedia'),
)
await page.reload({ waitUntil: 'networkidle0' })
await waitText('Proses dokumen')
check('BM survives a refresh', (await lang()) === 'ms' && (await text()).includes('Proses dokumen'))
let stored = await storage()
check(
  'only the language is stored in the browser',
  JSON.stringify(stored.local) === JSON.stringify({ 'ocr-platform.language': 'ms' }) &&
    Object.keys(stored.session).length === 0,
  JSON.stringify(stored),
)
await page.focus('button[lang=en]')
await page.keyboard.press('Enter')
await waitText('Process document', 5000)
check('switch works from the keyboard', (await lang()) === 'en')
check('tab title back in English', (await page.title()) === 'OCR Platform', await page.title())
await setLanguage('ms')
await waitText('Proses dokumen', 5000)

// ── Validation and review page in BM; OCR text untouched ────────────────────
await upload('notes.docx')
check('validation error translated', await waitText('Format fail ini tidak disokong', 3000))
await upload('three-pages.pdf')
await s.processScenario('standard', { fresh: false })
await waitText('Dokumen asal')
t = await text()
check(
  'review page in BM',
  t.includes('Dokumen asal') && t.includes('Kembali ke muat naik') && t.includes('Eksport'),
)
check(
  'correction hint translated (and no simulated notice)',
  t.includes('Nampak kesilapan?') && !/simulasi/i.test(t),
)
check('OCR text is not translated', t.includes('Community Library Annual Notice'))
check('page quality label translated', /Kelihatan baik|Sila semak|Tiada teks ditemui/.test(t))
await setLanguage('en')
await waitText('Original document', 5000)
check(
  'review page back in EN, OCR text unchanged',
  (await text()).includes('Community Library Annual Notice'),
)

// ── Assistant ───────────────────────────────────────────────────────────────
await page.click('button[aria-label="Open AI Assistant"]')
await page.waitForSelector('#assistant-panel')
await wait(1500)
t = await text()
check('assistant opens', (await page.$('#assistant-panel')) !== null)
check(
  'consent off by default',
  await page.$eval('#assistant-panel input[type=checkbox]', (c) => !c.checked),
)
check(
  'consent says where shared text goes',
  mode === 'disabled' || /runs on this platform’s own server|separate server set up/.test(t),
)
check(
  'consent label shown, no simulated-data warning',
  t.includes('Allow assistant to use extracted document text') && !/simulated/i.test(t),
)
check(
  'message box labelled',
  await page.$eval('#assistant-panel textarea', (el) =>
    Boolean(document.querySelector(`label[for="${el.id}"]`)?.textContent),
  ),
)

if (mode === 'live') {
  check('status line shows the model', t.includes(`Ready · ${status.model}`))
  check(
    'message box focused once ready',
    await page.evaluate(() => document.activeElement?.tagName === 'TEXTAREA'),
  )
  const english = await ask('Explain OCR in one short sentence.')
  check('EN question answered', Boolean(english) && english.length > 10, JSON.stringify(english))
  let body = chatBodies.at(-1)
  check(
    'EN request: language en, no document text',
    body.language === 'en' &&
      body.include_document_context === false &&
      !('document_context' in body),
  )
  await setLanguage('ms')
  await waitText('Pembantu AI', 5000)
  t = await text()
  check(
    'assistant UI in BM',
    t.includes('Benarkan pembantu menggunakan teks dokumen yang diekstrak') &&
      t.includes(`Sedia · ${status.model}`),
  )
  const malay = await ask('Terangkan OCR dalam satu ayat ringkas.')
  body = chatBodies.at(-1)
  check('BM question answered', Boolean(malay) && malay.length > 10, JSON.stringify(malay))
  if (fakeModel) {
    check(
      'answers come from the model server, in the asked language',
      /^Fake assistant reply/.test(english ?? '') &&
        /^Jawapan pembantu palsu/.test(malay ?? '') &&
        /Tiada teks dokumen dikongsi/.test(malay ?? ''),
      JSON.stringify([english, malay]),
    )
  }
  check(
    'BM request: language ms, history sent',
    body.language === 'ms' && body.history.length === 2,
  )
  await page.click('#assistant-panel input[type=checkbox]')
  check(
    '"this page" is the default scope',
    await page.$eval('input[name=assistant-scope][value=page]', (r) => r.checked),
  )
  const answer = await ask('Apakah tajuk dokumen ini?')
  body = chatBodies.at(-1)
  check(
    'opt-in sends this page only (no "simulated" flag)',
    body.include_document_context === true &&
      !('document_is_simulated' in body) &&
      body.document_context.includes('Community Library Annual Notice') &&
      !body.document_context.includes('[Page 2]'),
  )
  check(
    'answer uses the document',
    // The fake says whether the document text reached the model; a real model names the title.
    fakeModel
      ? /Teks dokumen disertakan bersama soalan anda/.test(answer ?? '')
      : /Community Library/i.test(answer ?? ''),
    JSON.stringify(answer),
  )
  check('reply marked as using document text', (await text()).includes('Teks dokumen digunakan'))
  await shot('assistant-ms.png')
  stored = await storage()
  check(
    'no document text or chat in browser storage',
    !JSON.stringify(stored).includes('Community') && Object.keys(stored.local).length === 1,
  )
  await page.click('#assistant-panel button[aria-label="Kosongkan perbualan"]')
  check('clear conversation', (await bubbles()).length === 0)
  await page.focus('#assistant-panel textarea')
  await page.keyboard.press('Escape')
  await wait(200)
  check('Escape closes the panel', (await page.$('#assistant-panel')) === null)
  check(
    'focus returns to the launcher',
    await page.evaluate(
      () => document.activeElement?.getAttribute('aria-label') === 'Buka Pembantu AI',
    ),
  )
  await page.click('button[aria-label="Buka Pembantu AI"]')
  await page.waitForSelector('#assistant-panel')
  check(
    'consent kept for the same result',
    await page.$eval('#assistant-panel input[type=checkbox]', (c) => c.checked),
  )
  await page.click('#assistant-panel button[aria-label="Tutup Pembantu AI"]')
} else {
  check('assistant reports it is unavailable', /currently unavailable|turned off/.test(t))
  await page.click('#assistant-panel button[aria-label="Close AI Assistant"]')
  await setLanguage('ms')
  await waitText('Proses dokumen', 5000).catch(() => null)
}

// ── Faked unavailable / loading / error states ──────────────────────────────
const unavailable = {
  enabled: true,
  available: false,
  mode: 'live',
  provider: 'ollama',
  model: 'qwen3',
  reason: 'assistant_unreachable',
  max_message_chars: 2000,
  max_context_chars: 12000,
  model_location: 'platform_server',
}
const ready = { ...unavailable, available: true, reason: null }
override = (request, url) =>
  url.pathname.endsWith('/status')
    ? request.respond({
        status: 200,
        headers: cors,
        contentType: 'application/json',
        body: JSON.stringify(unavailable),
      })
    : request.continue()
await page.click('button[aria-label="Buka Pembantu AI"]')
check('unavailable state (BM)', await waitText('Pembantu AI tidak tersedia buat masa ini.', 5000))
check(
  'input disabled when unavailable',
  await page.$eval('#assistant-panel textarea', (el) => el.disabled),
)
await setLanguage('en')
check('unavailable state (EN)', await waitText('AI Assistant is currently unavailable.', 5000))
await page.click('#assistant-panel button[aria-label="Close AI Assistant"]')

override = async (request, url) => {
  if (url.pathname.endsWith('/status')) {
    return request.respond({
      status: 200,
      headers: cors,
      contentType: 'application/json',
      body: JSON.stringify(ready),
    })
  }
  if (url.pathname.endsWith('/chat') && request.method() === 'POST') {
    await wait(1500)
    return request.respond({
      status: 503,
      headers: cors,
      contentType: 'application/json',
      body: JSON.stringify({
        error: {
          code: 'assistant_unreachable',
          message: 'The AI assistant is currently unavailable.',
        },
      }),
    })
  }
  return request.continue()
}
await page.click('button[aria-label="Open AI Assistant"]')
await page
  .waitForFunction(() => !document.querySelector('#assistant-panel textarea')?.disabled, {
    timeout: 5000,
  })
  .catch(() => null)
await setValue('#assistant-panel textarea', 'Hello?')
await page.click('#assistant-panel button[type=submit]')
check('loading indicator', await waitText('Thinking…', 1000))
await setLanguage('ms')
const errorShown = await page
  .waitForFunction(
    () =>
      document
        .querySelector('#assistant-panel [role=alert]')
        ?.innerText.includes('Pembantu AI tidak tersedia'),
    { timeout: 6000 },
  )
  .then(() => true)
  .catch(() => false)
check('chat error shown in BM (role=alert)', errorShown)
await setLanguage('en')
check(
  'error follows a later language switch',
  await waitText('The AI assistant is currently unavailable.', 5000),
)
override = null
await page.click('#assistant-panel button[aria-label="Close AI Assistant"]')
await setLanguage('ms')
await waitText('Proses dokumen', 3000).catch(() => null)

// ── Phone ───────────────────────────────────────────────────────────────────
await page.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true }) // reloads
await page.waitForSelector('button[aria-label="Buka Pembantu AI"]')
check('BM still selected after reload on a phone', (await lang()) === 'ms')
check(
  'mobile: no horizontal overflow',
  await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
)
await page.click('button[aria-label="Buka Pembantu AI"]')
await page.waitForSelector('#assistant-panel')
const box = await page.$eval('#assistant-panel', (el) => {
  const r = el.getBoundingClientRect()
  return { left: r.left, width: r.width, viewport: innerWidth }
})
check(
  'mobile: assistant is a full-width sheet',
  box.left === 0 && Math.abs(box.width - box.viewport) < 1,
)
await shot('assistant-mobile.png')

// The faked 503 is logged by Chrome as a failed resource; that is expected.
await s.finish({ ignoreConsole: [/status of 503/] })
