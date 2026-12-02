/**
 * Turns OCR service warnings into wording for people with no OCR background, as translation keys
 * (ocrWarnings.* in the locale files). The service's original text stays available under
 * "Technical details" and is never translated. Page quality labels are quality.* in the locales.
 */
import type { Message } from '../i18n/i18n'

// Patterns match the warning texts produced by ocr-service-main/app/pipeline.py.
// The service numbers pages from 0; people count from 1.
const WARNING_RULES: { pattern: RegExp; describe: (match: RegExpMatchArray) => Message }[] = [
  {
    pattern: /^(\d+) picture caption\(s\) failed/,
    describe: (m) => ({ key: 'ocrWarnings.picturesFailed', values: { count: Number(m[1]) } }),
  },
  { pattern: /used nemoretriever-ocr fallback/, describe: () => ({ key: 'ocrWarnings.fallback' }) },
  {
    pattern: /trimmed by degeneracy guard .*output cut/,
    describe: () => ({ key: 'ocrWarnings.cutOff' }),
  },
  {
    pattern: /trimmed by degeneracy guard .*repeated material removed/,
    describe: () => ({ key: 'ocrWarnings.repeatedRemoved' }),
  },
  { pattern: /^no text recognised/, describe: () => ({ key: 'ocrWarnings.noText' }) },
  {
    pattern: /^text layer read with low confidence/,
    describe: () => ({ key: 'ocrWarnings.textLayerLow' }),
  },
]

export interface PlainWarning {
  /** 1-based page number, or null for document-level warnings. */
  page: number | null
  message: Message
  original: string
}

export function describeWarning(original: string): PlainWarning {
  const pageMatch = original.match(/^page (\d+): (.*)$/s)
  const page = pageMatch ? Number(pageMatch[1]) + 1 : null
  const detail = pageMatch ? pageMatch[2] : original
  for (const rule of WARNING_RULES) {
    const match = detail.match(rule.pattern)
    if (match) return { page, message: rule.describe(match), original }
  }
  return { page, message: { key: 'ocrWarnings.generic' }, original }
}
