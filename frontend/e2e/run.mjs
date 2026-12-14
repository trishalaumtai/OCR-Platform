/**
 * Runs every browser walkthrough in turn: `npm run e2e` (all) or `npm run e2e -- workflow`.
 * Needs the fake OCR/model servers, the backend pointed at them (APP_ENV=development) and the
 * frontend dev server running (see e2e/lib.mjs).
 */
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { API } from './lib.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SUITES = [
  'workflow',
  'language-assistant',
  'jobs-and-pictures',
  'export-files',
  'documents',
  'batches',
  'accessibility',
  'key-info-ai',
  'compare-and-formats',
]
const wanted = process.argv.slice(2)
const suites = wanted.length ? SUITES.filter((name) => wanted.includes(name)) : SUITES

let health = null
try {
  health = await (await fetch(`${API}/health`)).json()
} catch {
  console.error(`Backend not reachable at ${API}. Start it first (see README).`)
  process.exit(2)
}
if (health.ocr_service !== 'ready') {
  console.error(
    `The OCR service is "${health.ocr_service}". The walkthroughs need the fake OCR service ` +
      '(python -m tests.fakes.serve) and the backend pointed at it (see e2e/lib.mjs).',
  )
  process.exit(2)
}

const failed = []
for (const suite of suites) {
  console.log(`\n=== ${suite}`)
  const result = spawnSync(process.execPath, [path.join(here, `${suite}.mjs`)], {
    stdio: 'inherit',
  })
  if (result.status !== 0) failed.push(suite)
}
console.log(
  failed.length ? `\nFailed: ${failed.join(', ')}` : `\nAll ${suites.length} walkthroughs passed.`,
)
process.exitCode = failed.length ? 1 : 0
