import { describe, expect, it } from 'vitest'
import { padRows, parseLatexTable, parseLatexTableGrid, rowsToLatexTable } from './latexTable'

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
    ['not a table', 'just some text'],
    [
      'a nested environment',
      String.raw`\begin{tabular}{l} \begin{itemize} x \end{itemize} \end{tabular}`,
    ],
    ['a malformed span', String.raw`\begin{tabular}{ll} \multicolumn{two}{c}{Total} \end{tabular}`],
  ])('returns null for %s, so the original is shown instead', (_, latex) => {
    expect(parseLatexTable(latex)).toBeNull()
  })

  it('reads merged cells (\\multicolumn, \\multirow), as the exports do', () => {
    // The same table as the backend's export tests (tests/test_exports.py MERGED).
    const latex = String.raw`\begin{tabular}{|l|c|c|}
\hline
\multirow{2}{*}{Kawasan} & \multicolumn{2}{c}{Jualan} \\ \cline{2-3}
 & 2023 & 2024 \\
\hline
Utara & 1,234.50 & -3 \\
Selatan & 45\% & 2024-03-15 \\
\hline
\end{tabular}`
    expect(parseLatexTableGrid(latex)).toEqual({
      rows: [
        ['Kawasan', 'Jualan', ''],
        ['', '2023', '2024'],
        ['Utara', '1,234.50', '-3'],
        ['Selatan', '45%', '2024-03-15'],
      ],
      merges: [
        [0, 0, 1, 0],
        [0, 1, 0, 2],
      ],
    })
  })

  it('reads a total row spread over several columns', () => {
    const latex = String.raw`\begin{tabular}{lll} Item & Qty & Price \\ Pen & 2 & 3.00 \\ \multicolumn{2}{r}{\textbf{Total}} & 3.00 \\ \end{tabular}`
    expect(parseLatexTableGrid(latex)).toEqual({
      rows: [
        ['Item', 'Qty', 'Price'],
        ['Pen', '2', '3.00'],
        ['Total', '', '3.00'],
      ],
      merges: [[2, 0, 2, 1]],
    })
  })

  it('moves the text of a negative \\multirow to the top of its area', () => {
    const latex = String.raw`\begin{tabular}{ll} & a \\ \multirow{-2}{*}{Both} & b \\ \end{tabular}`
    expect(parseLatexTableGrid(latex)).toEqual({
      rows: [
        ['Both', 'a'],
        ['', 'b'],
      ],
      merges: [[0, 0, 1, 0]],
    })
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

// Finding 1.1: synthetic tables shaped like the live OCR output (same cases as the backend's
// tests/test_table_cell_markup.py).
describe('parseLatexTable: markup left in cells', () => {
  it('reads \\linebreak{} and \\newline inside cells as a space', () => {
    const latex = String.raw`\begin{tabular}{lll}
\thead{Item \linebreak{}name} & \thead{Unit\linebreak price} & Qty\newline{}ordered \\
Pen & 2.00 & 3 \\
\end{tabular}`
    expect(parseLatexTable(latex)).toEqual([
      ['Item name', 'Unit price', 'Qty ordered'],
      ['Pen', '2.00', '3'],
    ])
  })

  it('does not let an unclosed header cell swallow the rest of the table', () => {
    const latex = String.raw`\begin{tabular}{lllll}
\thead{} & \thead{Year \linebreak{}one} & \thead{Year \linebreak{}two} & \thead{Year \linebreak{}three} & \thead{Year \linebreak{}\\
A & 1 & 2 & 3 & 4 \\
B & 5 & 6 & 7 & 8 \\
\end{tabular}`
    expect(parseLatexTable(latex)).toEqual([
      ['', 'Year one', 'Year two', 'Year three', 'Year'],
      ['A', '1', '2', '3', '4'],
      ['B', '5', '6', '7', '8'],
    ])
  })

  it('drops a stray closing brace', () => {
    expect(
      parseLatexTable('\\begin{tabular}{ll}\nA} & 1 \\\\\nB & 2 \\\\\n\\end{tabular}'),
    ).toEqual([
      ['A', '1'],
      ['B', '2'],
    ])
  })

  it('removes layout switches left in cells', () => {
    const latex = String.raw`\begin{tabular}{ll}
\centering Name & \raggedright\arraybackslash Total \\
A & 1 \\
\end{tabular}`
    expect(parseLatexTable(latex)).toEqual([
      ['Name', 'Total'],
      ['A', '1'],
    ])
  })

  it('keeps a double backslash before the word newline as a row break', () => {
    expect(parseLatexTable('\\begin{tabular}{l}\nA \\\\newline \\\\\n\\end{tabular}')).toEqual([
      ['A'],
      ['newline'],
    ])
  })
})
