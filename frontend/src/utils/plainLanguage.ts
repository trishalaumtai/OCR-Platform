/**
 * Turns OCR service output into wording for people with no OCR background.
 * The original technical text stays available under "Technical details".
 */
import type { PageQuality } from '../types/ocr'

export const QUALITY_LABELS: Record<PageQuality, { label: string; hint: string }> = {
  ok: { label: 'Looks good', hint: 'This page was read cleanly.' },
  review: {
    label: 'Please check',
    hint: 'Something on this page may be missing or wrong. Compare it with the original.',
  },
  empty: { label: 'No text found', hint: 'No text could be found on this page.' },
}

// Patterns match the warning texts produced by ocr-service-main/app/pipeline.py.
// The service numbers pages from 0; people count from 1.
const WARNING_RULES: { pattern: RegExp; describe: (match: RegExpMatchArray) => string }[] = [
  {
    pattern: /^(\d+) picture caption\(s\) failed/,
    describe: (m) =>
      `${m[1] === '1' ? 'One image' : `${m[1]} images`} could not be described automatically.`,
  },
  {
    pattern: /used nemoretriever-ocr fallback/,
    describe: () =>
      'This page was read with the backup reader, so the layout may be less accurate.',
  },
  {
    pattern: /trimmed by degeneracy guard .*output cut/,
    describe: () => 'Part of this page may be missing (the reading stopped early).',
  },
  {
    pattern: /trimmed by degeneracy guard .*repeated material removed/,
    describe: () => 'Some repeated text was removed from this page.',
  },
  { pattern: /^no text recognised/, describe: () => 'No text was found on this page.' },
  {
    pattern: /^text layer read with low confidence/,
    describe: () => 'The text on this page may be broken up or out of order.',
  },
]

export interface PlainWarning {
  /** 1-based page number, or null for document-level warnings. */
  page: number | null
  message: string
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
  return {
    page,
    message: 'Something did not go perfectly here. Please check the result.',
    original,
  }
}
