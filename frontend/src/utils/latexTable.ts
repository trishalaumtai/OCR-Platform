/**
 * Reader for the LaTeX tables the OCR service returns (\begin{tabular} ... \end{tabular}, rows
 * split by \\, cells by &), including merged cells written with \multicolumn / \multirow. The same
 * rules as the backend's parse_latex_table (services/exports/common.py), so the review page, the
 * Excel and the CSV exports read a table the same way.
 *
 * Conservative: anything it does not understand (nested environments, malformed spans) returns
 * null, and the caller shows the original text instead of a possibly wrong table.
 */
import { stripInlineMarkup } from './inlineMarkup'

/** [row0, col0, row1, col1], inclusive: a merged area whose text sits in its top-left cell. */
export type Merge = [number, number, number, number]

export interface ParsedTable {
  /** Rectangular; a merged area keeps its text in its top-left cell and '' elsewhere. */
  rows: string[][]
  merges: Merge[]
}

const RULES =
  /\\(?:hline|toprule|midrule|bottomrule|hdashline|endhead|endfirsthead|endfoot|endlastfoot)\b|\\(?:cline|cmidrule)(?:\([^)]*\))?\{[^}]*\}/g
const NESTED = /\\begin\{(?!tabular\})/
const TABULAR =
  /\\begin\{tabular\}\s*(?:\{(?:[^{}]|\{[^{}]*\})*\})?([\s\S]*?)(?:\\end\{tabular\}|$)/

/** The table as rows of cell text (merged areas: text in the top-left cell), or null. */
export function parseLatexTable(latex: string): string[][] | null {
  return parseLatexTableGrid(latex)?.rows ?? null
}

export function parseLatexTableGrid(latex: string): ParsedTable | null {
  const match = latex.replace(/\r\n?/g, '\n').match(TABULAR)
  if (!match) return null
  let body = match[1]
  if (NESTED.test(body) || body.includes('\\begin{tabular}')) return null
  body = balanceRows(body.replace(RULES, '').replaceAll('\\tabularnewline', '\\\\'))

  const rawRows: string[][] = []
  for (let row of splitTop(body, '\\\\')) {
    row = row.replace(/^\s*\[[^\]]*\]/, '').trim() // "\\[2pt]" spacing after a row break
    if (row) rawRows.push(splitTop(row, '&'))
  }
  if (rawRows.length === 0) return null

  const cells = new Map<string, string>()
  const merges: Merge[] = []
  const widths: number[] = []
  for (let r = 0; r < rawRows.length; r++) {
    let c = 0
    for (const raw of rawRows[r]) {
      let colspan = 1
      let rowspan = 1
      let content = raw
      const multi = spanCommand(content, 'multicolumn')
      if (multi === null && content.includes('\\multicolumn')) return null
      if (multi) {
        colspan = Number(multi.args[0].trim())
        content = multi.content
      }
      const multiRow = spanCommand(content, 'multirow')
      if (multiRow === null && content.includes('\\multirow')) return null
      if (multiRow) {
        rowspan = Number(multiRow.args[0].trim())
        content = multiRow.content
      }
      if (!Number.isInteger(colspan) || !Number.isInteger(rowspan)) return null
      if (colspan < 1 || colspan > 100 || rowspan === 0 || Math.abs(rowspan) > 100) return null
      cells.set(`${r},${c}`, unescapeCell(content))
      if (colspan > 1 || Math.abs(rowspan) > 1) {
        const [r0, r1] =
          rowspan > 0
            ? [r, Math.min(r + rowspan - 1, rawRows.length - 1)]
            : [Math.max(0, r + rowspan + 1), r] // \multirow{-n}: text written in the last row
        merges.push([r0, c, r1, c + colspan - 1])
      }
      c += colspan
    }
    widths.push(c)
  }

  const width = Math.max(...widths)
  const rows = rawRows.map((_, r) =>
    Array.from({ length: width }, (_, c) => cells.get(`${r},${c}`) ?? ''),
  )

  const final: Merge[] = []
  const taken = new Set<string>()
  for (const [r0, c0, r1, c1] of merges) {
    if (r0 === r1 && c0 === c1) continue
    // Text for a negative \multirow sits in the last row: move it to the top-left cell.
    if (!rows[r0][c0]) {
      for (let r = r0; r <= r1; r++) {
        if (rows[r][c0]) {
          rows[r0][c0] = rows[r][c0]
          rows[r][c0] = ''
          break
        }
      }
    }
    const area: string[] = []
    for (let r = r0; r <= r1; r++) for (let c = c0; c <= c1; c++) area.push(`${r},${c}`)
    const hidesText = area.some((key, i) => {
      if (i === 0) return false
      const [r, c] = key.split(',').map(Number)
      return Boolean(rows[r][c])
    })
    // Conservative: a merge never hides text, and merges never overlap.
    if (hidesText || area.some((key) => taken.has(key))) {
      if (r1 > r0 && c1 > c0) {
        // keep the horizontal part if that is consistent
        const rowArea = Array.from({ length: c1 - c0 + 1 }, (_, i) => `${r0},${c0 + i}`)
        const rowHides = rowArea.slice(1).some((key) => rows[r0][Number(key.split(',')[1])])
        if (!rowHides && !rowArea.some((key) => taken.has(key))) {
          final.push([r0, c0, r0, c1])
          rowArea.forEach((key) => taken.add(key))
        }
      }
      continue
    }
    final.push([r0, c0, r1, c1])
    area.forEach((key) => taken.add(key))
  }
  return { rows, merges: final }
}

/** Splits on `sep` ("&" or "\\") outside braces, ignoring escaped "\&". */
function splitTop(text: string, sep: '&' | '\\\\'): string[] {
  const parts: string[] = []
  let depth = 0
  let start = 0
  let i = 0
  while (i < text.length) {
    const ch = text[i]
    if (ch === '\\') {
      if (sep === '\\\\' && depth === 0 && text.startsWith('\\\\', i)) {
        parts.push(text.slice(start, i))
        i += 2
        start = i
        continue
      }
      i += 2 // escaped char or command start: never a separator
      continue
    }
    if (ch === '{') depth++
    else if (ch === '}') depth = Math.max(0, depth - 1)
    else if (ch === sep && depth === 0) {
      parts.push(text.slice(start, i))
      start = i + 1
    }
    i++
  }
  parts.push(text.slice(start))
  return parts
}

/** Unescaped "{" and "}" in `text`. */
function braceCounts(text: string): [number, number] {
  let opens = 0
  let closes = 0
  for (let i = 0; i < text.length; i++) {
    if (text[i] === '\\') i++
    else if (text[i] === '{') opens++
    else if (text[i] === '}') closes++
  }
  return [opens, closes]
}

const ROW_END = /^[ \t]*(?:\[[^\]\n]*\])?[ \t]*(?:\n|$)/

/**
 * Repairs a table whose braces do not balance, e.g. a header cell `\thead{Total \\` the OCR never
 * closed: without this every row after it lands inside that one cell. A row break at the end of a
 * line closes any group still open there; a stray "}" is dropped. Same rule as the backend.
 */
function balanceRows(body: string): string {
  const [opens, closes] = braceCounts(body)
  if (opens === closes) return body
  let out = ''
  let depth = 0
  let i = 0
  while (i < body.length) {
    const ch = body[i]
    if (ch === '\\') {
      if (body.startsWith('\\\\', i) && depth > 0 && ROW_END.test(body.slice(i + 2))) {
        out += '}'.repeat(depth)
        depth = 0
      }
      out += body.slice(i, i + 2)
      i += 2
      continue
    }
    if (ch === '{') depth++
    else if (ch === '}') {
      if (depth === 0) {
        i++
        continue
      }
      depth--
    }
    out += ch
    i++
  }
  return out + '}'.repeat(depth)
}

/** A {...} group starting at `pos`: [inner text, position after it], or null. */
function readGroup(text: string, pos: number): [string, number] | null {
  if (text[pos] !== '{') return null
  let depth = 0
  for (let i = pos; i < text.length; i++) {
    if (text[i] === '\\') {
      i++
      continue
    }
    if (text[i] === '{') depth++
    else if (text[i] === '}' && --depth === 0) return [text.slice(pos + 1, i), i + 1]
  }
  return null
}

/** `\name[opt]{a}{b}{content}` filling the whole cell -> { args: [a, b], content }. */
function spanCommand(cell: string, name: string): { args: string[]; content: string } | null {
  const match = new RegExp(String.raw`^\s*\\${name}\s*(?:\[[^\]]*\])?\s*`).exec(cell)
  if (!match) return null
  let pos = match[0].length
  const values: string[] = []
  const skipSpace = () => {
    while (pos < cell.length && /\s/.test(cell[pos])) pos++
  }
  for (let n = 0; n < 3; n++) {
    skipSpace()
    if (cell[pos] === '[') {
      // optional argument between groups (\multirow)
      const close = cell.indexOf(']', pos)
      if (close < 0) return null
      pos = close + 1
      skipSpace()
    }
    const group = readGroup(cell, pos)
    if (!group) return null
    values.push(group[0])
    pos = group[1]
  }
  if (cell.slice(pos).trim()) return null // text after the command: not a cell we understand
  return { args: values.slice(0, 2), content: values[2] }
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

// Formatting commands the OCR service wraps cell text in (e.g. \thead{Qty} for header cells): the
// text is kept, the command dropped. Same list as the backend (services/exports/common.py).
const TEXT_COMMAND_NAMES =
  'textbf|textit|emph|underline|textrm|textsf|texttt|mbox|makecell|thead|makebox|shortstack|text|textsuperscript|textsubscript|textnormal|textup|textsc'
const TEXT_COMMANDS = new RegExp(
  String.raw`\\(?:${TEXT_COMMAND_NAMES})\s*(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}`,
  'g',
)
const OPEN_TEXT_COMMAND = new RegExp(
  String.raw`\\(?:${TEXT_COMMAND_NAMES})\s*(?:\[[^\]]*\])?\{`,
  'g',
)
/** A line break inside a cell (\linebreak{}, \newline): read as a space. */
const CELL_BREAK = /(?<!\\)\\(?:linebreak|newline)(?![A-Za-z])\s*(?:\[[^\]]*\])?(?:\s*\{\s*\})?/g
/** Layout switches with no text of their own, left in a cell by some OCR output. */
const CELL_SWITCHES =
  /\\(?:centering|raggedright|raggedleft|arraybackslash|bfseries|itshape|normalfont|small|footnotesize|hfill|par|noindent|null)(?![A-Za-z])\s*(?:\{\s*\})?/g

function unescapeCell(cell: string): string {
  let text = stripInlineMarkup(cell.trim()).replace(CELL_BREAK, ' ').replace(CELL_SWITCHES, ' ')
  for (let i = 0; i < 3; i++)
    text = text.replace(TEXT_COMMANDS, (_m, inner: string) => inner.replace(/\\\\/g, ' '))
  if (text.search(OPEN_TEXT_COMMAND) >= 0) {
    // a formatting command left open: keep its text
    text = text.replace(OPEN_TEXT_COMMAND, '')
    const [opens, closes] = braceCounts(text)
    if (opens !== closes) text = text.replace(/(?<!\\)[{}]/g, '')
  }
  return text
    .replace(/\\([&%$#_{}])/g, '$1')
    .replaceAll('\\textbackslash', '\\')
    .replace(/~/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

/** Removes the \( \) or \[ \] delimiters around a formula for plain-text display. */
export function stripFormulaDelimiters(latex: string): string {
  return latex.replace(/^\s*\\[([]\s*/, '').replace(/\s*\\[)\]]\s*$/, '')
}

/**
 * Writes rows back as a simple LaTeX table, the reverse of `parseLatexTable`. Used when a reviewer
 * corrects table cells, so the edited table keeps the same shape as the OCR service's tables and
 * every view and export reads it the same way. Special characters are escaped so a cell containing
 * "&" or "%" cannot split or break the table.
 */
export function rowsToLatexTable(rows: string[][]): string {
  const padded = rows.length > 0 ? padRows(rows) : [['']]
  const width = padded[0].length
  const body = padded.map((row) => `${row.map(escapeCell).join(' & ')} \\\\`).join('\n')
  return `\\begin{tabular}{${'l'.repeat(width)}}\n${body}\n\\end{tabular}`
}

function escapeCell(cell: string): string {
  return cell
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\\/g, '')
    .replace(/([&%$#_{}])/g, '\\$1')
}
