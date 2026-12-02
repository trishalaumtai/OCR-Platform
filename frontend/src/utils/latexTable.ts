/**
 * Minimal reader for the simple LaTeX tables the OCR service returns
 * (\begin{tabular} ... \end{tabular}, rows split by \\, cells by &).
 *
 * Deliberately conservative: anything it does not understand (merged cells via
 * \multicolumn / \multirow, nested tables) returns null, and the caller shows the
 * original text instead of a possibly wrong table. Full table support is a Week 2 task.
 */
const UNSUPPORTED = /\\(multicolumn|multirow|begin\{(?!tabular))/

export function parseLatexTable(latex: string): string[][] | null {
  const body = latex.match(/\\begin\{tabular\}\s*(?:\{[^}]*\})?([\s\S]*?)(?:\\end\{tabular\}|$)/)
  if (!body || UNSUPPORTED.test(body[1])) return null

  const rows = body[1]
    .replace(/\\(hline|toprule|midrule|bottomrule)/g, '')
    .split(/\\\\/)
    .map((row) => row.trim())
    .filter(Boolean)
    .map((row) => row.split(/(?<!\\)&/).map(unescapeCell))

  return rows.length > 0 ? padRows(rows) : null
}

/**
 * Makes every row as wide as the widest one, so a row with a missing cell (common in OCR output,
 * or in a table that was cut off) still lines up with its columns instead of shifting left.
 */
export function padRows(rows: string[][]): string[][] {
  const width = Math.max(...rows.map((row) => row.length))
  return rows.map((row) =>
    row.length === width ? row : [...row, ...Array<string>(width - row.length).fill('')],
  )
}

function unescapeCell(cell: string): string {
  return cell
    .trim()
    .replace(/\\([&%$#_{}])/g, '$1')
    .replace(/\s+/g, ' ')
}

/** Removes the \( \) or \[ \] delimiters around a formula for plain-text display. */
export function stripFormulaDelimiters(latex: string): string {
  return latex.replace(/^\s*\\[([]\s*/, '').replace(/\s*\\[)\]]\s*$/, '')
}
