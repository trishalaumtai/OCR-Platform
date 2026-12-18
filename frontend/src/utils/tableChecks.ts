/**
 * Arithmetic checks on the tables the OCR read (user testing finding 1.2): a figure misread as a
 * neighbouring one (e.g. "Total equity" showing the Net profit cell above it) leaves a total that
 * no longer adds up. Two checks, both lenient so a correct table is not flagged:
 *
 * - a "Total" column: each row's total must equal the cells before it (all of them, or the ones
 *   since the previous total column, with or without that subtotal), or two of them multiplied
 *   (Qty x Price);
 * - a "Total" row: each figure must equal a run of the figures directly above it.
 *
 * Only finds sums that do not match; it never says which cell is wrong, so the reader checks the
 * row or column against the original.
 */
import type { ParsedTable } from './latexTable'

export interface SumIssue {
  /** Row and column of the total that does not match (zero-based, in the parsed grid). */
  row: number
  col: number
  /** 'row': a Total column across the row; 'column': a Total row down the column. */
  kind: 'row' | 'column'
  found: number
  /** The closest sum the check could make from the other cells. */
  expected: number
}

const TOTAL_LABEL = /\b(?:total|totals|jumlah|sub-?total|grand total)\b/i
const DASHES = /^[-–—]+$/
// "1,972,520", "(12,345)", "-3.5", "RM 1,000.00", "$ 12": thousands commas must be well formed.
const NUMBER =
  /^(?:rm|\$|usd|myr|s\$)?\s*(\()?\s*([-–+]?)\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*(\))?$/i

/** The cell as a number, 0 for a dash ("-" means nil in a statement), or null if not a figure. */
export function cellNumber(cell: string): { value: number; decimals: number } | null {
  const text = cell.trim()
  if (DASHES.test(text)) return { value: 0, decimals: 0 }
  const match = NUMBER.exec(text)
  if (!match) return null
  const [, open, sign, whole, fraction = '', close] = match
  if (Boolean(open) !== Boolean(close)) return null
  const value = Number(`${whole.replaceAll(',', '')}.${fraction || '0'}`)
  const negative = Boolean(open) || sign === '-' || sign === '–'
  return { value: negative ? -value : value, decimals: fraction.length }
}

/** A run of figures adds up to `total` when it is within rounding (half a unit per term). */
function matches(total: number, terms: number[], decimals: number): boolean {
  if (terms.length === 0) return false
  const unit = 10 ** -decimals
  const sum = terms.reduce((a, b) => a + b, 0)
  return Math.abs(sum - total) <= Math.max(unit, (terms.length * unit) / 2) + 1e-9
}

function closest(total: number, sums: number[]): number {
  return sums.reduce((best, s) => (Math.abs(s - total) < Math.abs(best - total) ? s : best))
}

function widthOf(table: ParsedTable): number {
  return table.rows[0]?.length ?? 0
}

/** Rows before the first one with a figure: the header. */
function headerRows(table: ParsedTable): number {
  for (let r = 0; r < table.rows.length; r++) {
    const figures = table.rows[r].filter((cell) => {
      const n = cellNumber(cell)
      return n !== null && !(n.decimals === 0 && n.value >= 1900 && n.value <= 2100) // a year
    })
    if (figures.length > 0) return r
  }
  return table.rows.length
}

function totalColumns(table: ParsedTable, header: number): number[] {
  const columns: number[] = []
  for (let c = 1; c < widthOf(table); c++) {
    // A merged header cell sits in its top-left column: look left across a merge too.
    const labels = table.rows.slice(0, header).map((row) => {
      if (row[c]) return row[c]
      const merge = table.merges.find(([r0, c0, r1, c1]) => c >= c0 && c <= c1 && r0 === r1)
      return merge ? table.rows[merge[0]][merge[1]] : ''
    })
    // Only the lowest label naming it counts ("Total equity" under "Attributable to owners").
    const own = labels.filter(Boolean).at(-1) ?? ''
    if (TOTAL_LABEL.test(own)) columns.push(c)
  }
  return columns
}

function rowChecks(table: ParsedTable, header: number): SumIssue[] {
  const issues: SumIssue[] = []
  const totals = totalColumns(table, header)
  for (const col of totals) {
    const previous = totals.filter((c) => c < col).at(-1)
    for (let r = header; r < table.rows.length; r++) {
      const total = cellNumber(table.rows[r][col])
      if (!total) continue
      const before: { col: number; value: number; decimals: number }[] = []
      for (let c = 0; c < col; c++) {
        const n = cellNumber(table.rows[r][c])
        if (n) before.push({ col: c, ...n })
      }
      const parts = before.filter((b) => !totals.includes(b.col))
      if (parts.length < 2) continue
      const decimals = Math.max(total.decimals, ...before.map((b) => b.decimals))
      const since = before.filter((b) => previous === undefined || b.col > previous)
      const withSubtotal = before.filter((b) => previous !== undefined && b.col >= previous)
      const candidates = [parts, since, withSubtotal].map((list) => list.map((b) => b.value))
      if (candidates.some((terms) => matches(total.value, terms, decimals))) continue
      if (isProduct(total.value, parts, decimals)) continue // Qty x Price on a receipt or invoice
      const sums = candidates.filter((t) => t.length > 0).map((t) => t.reduce((a, b) => a + b, 0))
      issues.push({
        row: r,
        col,
        kind: 'row',
        found: total.value,
        expected: closest(total.value, sums),
      })
    }
  }
  return issues
}

/** Whether two of the figures multiply to `total` (rounded to the total's decimals). */
function isProduct(total: number, parts: { value: number }[], decimals: number): boolean {
  const unit = 10 ** -decimals
  for (let i = 0; i < parts.length; i++)
    for (let j = i + 1; j < parts.length; j++)
      if (Math.abs(parts[i].value * parts[j].value - total) <= unit / 2 + 1e-9) return true
  return false
}

function rowLabel(row: string[]): string {
  return row.find((cell) => cell.trim() && cellNumber(cell) === null) ?? ''
}

function columnChecks(table: ParsedTable, header: number): SumIssue[] {
  const issues: SumIssue[] = []
  for (let r = header + 1; r < table.rows.length; r++) {
    if (!TOTAL_LABEL.test(rowLabel(table.rows[r]))) continue
    for (let col = 1; col < widthOf(table); col++) {
      const total = cellNumber(table.rows[r][col])
      if (!total) continue
      // Figures directly above, back to the header; a blank cell ends nothing (sections skip it).
      const above: { value: number; decimals: number }[] = []
      for (let k = r - 1; k >= header; k--) {
        const n = cellNumber(table.rows[k][col])
        if (n) above.push(n)
        else if (table.rows[k][col].trim()) break // text in the column: a new block
      }
      if (above.length < 2) continue
      const decimals = Math.max(total.decimals, ...above.map((a) => a.decimals))
      const sums: number[] = []
      let ok = false
      for (let length = 2; length <= above.length && !ok; length++) {
        const terms = above.slice(0, length).map((a) => a.value)
        sums.push(terms.reduce((a, b) => a + b, 0))
        // also first minus the rest (costs written without brackets under revenue)
        const [first, ...rest] = [...terms].reverse()
        sums.push(first - rest.reduce((a, b) => a + b, 0))
        ok =
          matches(total.value, terms, decimals) ||
          matches(total.value, [first, ...rest.map((x) => -x)], decimals)
      }
      // Subtotals: "Total assets" adds the subtotal rows, not the run above it. Any two or more
      // of the nearest non-zero figures may make the total.
      if (!ok) ok = subsetMatches(total.value, above, decimals)
      // "Total equity and liabilities": earlier Total rows, however far up.
      if (!ok) {
        const subtotals: { value: number }[] = []
        for (let k = r - 1; k >= header; k--) {
          const n = cellNumber(table.rows[k][col])
          if (n && TOTAL_LABEL.test(rowLabel(table.rows[k]))) subtotals.push(n)
        }
        ok = subsetMatches(total.value, subtotals, decimals)
      }
      if (!ok)
        issues.push({
          row: r,
          col,
          kind: 'column',
          found: total.value,
          expected: closest(total.value, sums),
        })
    }
  }
  return issues
}

const MAX_SUBSET_TERMS = 12

/** Whether two or more of the nearest non-zero figures add up to `total`. */
function subsetMatches(total: number, above: { value: number }[], decimals: number): boolean {
  const values = above
    .map((a) => a.value)
    .filter((v) => v !== 0)
    .slice(0, MAX_SUBSET_TERMS)
  for (let mask = 1; mask < 1 << values.length; mask++) {
    const terms = values.filter((_, i) => mask & (1 << i))
    if (terms.length >= 2 && matches(total, terms, decimals)) return true
  }
  return false
}

/** Every total in the table that does not add up, in reading order, each cell once. */
export function checkTableSums(table: ParsedTable): SumIssue[] {
  if (widthOf(table) < 3 || table.rows.length < 3) return []
  const header = headerRows(table)
  const seen = new Set<string>()
  const issues = [...rowChecks(table, header), ...columnChecks(table, header)].filter((issue) => {
    const key = `${issue.row},${issue.col}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return issues.sort((a, b) => a.row - b.row || a.col - b.col)
}
