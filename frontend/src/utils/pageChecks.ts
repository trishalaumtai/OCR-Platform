/**
 * The page badge ("Looks good" / "Please check"), user testing finding 1.3. The OCR service's own
 * page quality is kept, and the platform adds what it can check itself, so a page is not marked
 * "Looks good" when:
 *
 * - a table total on it does not add up (tableChecks.ts);
 * - an element's confidence is low (only the backup engine reports one; the main engine does not
 *   report confidence at all, so this cannot catch every misread word);
 * - an element was cut off.
 *
 * Run on the reviewed page (corrections applied), so fixing the figure clears the badge.
 */
import type { OcrElement, OcrPage, PageQuality } from '../types/ocr'
import { parseLatexTableGrid } from './latexTable'
import { checkTableSums, type SumIssue } from './tableChecks'

/** Below this confidence (only the backup engine reports one) an element asks for a second look. */
export const LOW_CONFIDENCE = 0.7

export type AttentionReason = 'service' | 'sums' | 'lowConfidence' | 'cutOff'

export function isLowConfidence(element: OcrElement): boolean {
  return element.confidence !== null && element.confidence < LOW_CONFIDENCE
}

/** The totals that do not add up in a table element (none if it is not a readable grid). */
export function tableSumIssues(latex: string): SumIssue[] {
  const grid = parseLatexTableGrid(latex)
  return grid ? checkTableSums(grid) : []
}

/** Why the page needs a second look, in the order they are shown; empty when it looks good. */
export function attentionReasons(page: OcrPage): AttentionReason[] {
  const reasons: AttentionReason[] = []
  if (page.quality === 'review') reasons.push('service')
  const tables = page.elements.filter((e) => e.type === 'Table' && e.text)
  if (tables.some((e) => tableSumIssues(e.text).length > 0)) reasons.push('sums')
  if (page.elements.some(isLowConfidence)) reasons.push('lowConfidence')
  if (page.elements.some((e) => e.truncated)) reasons.push('cutOff')
  return reasons
}

/** The service's quality, raised to "review" when the platform's own checks find something. */
export function pageQuality(page: OcrPage): PageQuality {
  if (page.quality === 'empty') return 'empty'
  return attentionReasons(page).length > 0 ? 'review' : 'ok'
}
