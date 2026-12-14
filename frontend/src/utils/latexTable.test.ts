import { describe, expect, it } from 'vitest'
import { padRows, parseLatexTable, rowsToLatexTable } from './latexTable'

describe('parseLatexTable', () => {
  it('reads the simple tables the OCR service returns', () => {
    const latex = String.raw`\begin{tabular}{|l|r|}
\hline
Item & Quantity \\
\hline
Pencils & 120 \\
Glue sticks & 45 \\
\hline
\end{tabular}`
    expect(parseLatexTable(latex)).toEqual([
      ['Item', 'Quantity'],
      ['Pencils', '120'],
      ['Glue sticks', '45'],
    ])
  })

  it('pads rows with missing cells so the columns stay aligned', () => {
    const latex = String.raw`\begin{tabular}{lll} A & B & C \\ 1 & 2 \\ 3 \end{tabular}`
    expect(parseLatexTable(latex)).toEqual([
      ['A', 'B', 'C'],
      ['1', '2', ''],
      ['3', '', ''],
    ])
  })

  it('still reads a table that was cut off (no \\end{tabular})', () => {
    expect(parseLatexTable(String.raw`\begin{tabular}{ll} Day & mm \\ Mon & 4`)).toEqual([
      ['Day', 'mm'],
      ['Mon', '4'],
    ])
  })

  it.each([
    ['merged cells', String.raw`\begin{tabular}{ll}\multicolumn{2}{c}{Total}\end{tabular}`],
    ['not a table', 'just some text'],
  ])('returns null for %s, so the original is shown instead', (_, latex) => {
    expect(parseLatexTable(latex)).toBeNull()
  })
  it('keeps the text of header cells marked with \\thead and other formatting', () => {
    const latex =
      '\\begin{tabular}{ll}\\thead{Description} & \\textbf{\\thead{Qty}} \\\\ Pen & 2 \\\\ \\end{tabular}'
    expect(parseLatexTable(latex)).toEqual([
      ['Description', 'Qty'],
      ['Pen', '2'],
    ])
  })
})

describe('padRows', () => {
  it('leaves even rows untouched', () => {
    const rows = [
      ['a', 'b'],
      ['c', 'd'],
    ]
    expect(padRows(rows)).toEqual(rows)
  })
})

describe('rowsToLatexTable', () => {
  it('round-trips through parseLatexTable', () => {
    const rows = [
      ['Item', 'Price'],
      ['Glue & tape', '50%'],
      ['Ruler', ''],
    ]
    const latex = rowsToLatexTable(rows)
    expect(latex).toBe(
      String.raw`\begin{tabular}{ll}
Item & Price \\
Glue \& tape & 50\% \\
Ruler &  \\
\end{tabular}`,
    )
    expect(parseLatexTable(latex)).toEqual(rows)
  })

  it('pads short rows and drops backslashes that would break the table', () => {
    expect(parseLatexTable(rowsToLatexTable([['a', 'b'], ['c\\\\d']]))).toEqual([
      ['a', 'b'],
      ['cd', ''],
    ])
  })
})
