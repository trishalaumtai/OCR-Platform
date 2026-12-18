/**
 * Whether the exports leave out page furniture repeated from an earlier page: running headers and
 * footers, page-number lines and the same logo on every page (user testing finding 2.1). On by
 * default; the first occurrence is always kept. The JSON and PDF exports keep everything whatever
 * this says. Remembered in this browser.
 */
export type ExportRepeats = 'leave_out' | 'keep'

const KEY = 'ocr.exportRepeats'

export function getExportRepeats(): ExportRepeats {
  try {
    return localStorage.getItem(KEY) === 'keep' ? 'keep' : 'leave_out'
  } catch {
    return 'leave_out' // storage blocked
  }
}

export function setExportRepeats(value: ExportRepeats): void {
  try {
    localStorage.setItem(KEY, value)
  } catch {
    // storage blocked: the choice lasts until the page is closed
  }
}
