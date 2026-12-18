import { describe, expect, it } from 'vitest'
import { parseLatexTableGrid } from './latexTable'
import { cellNumber, checkTableSums } from './tableChecks'

// Synthetic statements shaped like the quarterly report in user testing finding 1.2.
const EQUITY = (totalIncome: string) => String.raw`\begin{tabular}{lrrrr}
 & Share capital & Other reserves & Retained earnings & Total equity \\
At 1 January & 100,000 & 5,000 & 400,000 & 505,000 \\
Net profit & - & - & 60,250 & 60,250 \\
Other comprehensive income & - & (1,200) & - & (1,200) \\
Total comprehensive income & - & (1,200) & 60,250 & ${totalIncome} \\
Dividends & - & - & (20,000) & (20,000) \\
At 30 June & 100,000 & 3,800 & 440,250 & 544,050 \\
\end{tabular}`

const BALANCE = String.raw`\begin{tabular}{lrr}
 & 2024 & 2023 \\
Property & 1,000 & 900 \\
Investments & 500 & 450 \\
Total non-current assets & 1,500 & 1,350 \\
Cash & 300 & 280 \\
Receivables & 200 & 170 \\
Total current assets & 500 & 450 \\
Total assets & 2,000 & 1,800 \\
\end{tabular}`

function check(latex: string) {
  const grid = parseLatexTableGrid(latex)
  if (!grid) throw new Error('table did not parse')
  return checkTableSums(grid)
}

describe('cellNumber', () => {
  it('reads statement figures', () => {
    expect(cellNumber('1,972,520')).toEqual({ value: 1972520, decimals: 0 })
    expect(cellNumber('(1,200)')).toEqual({ value: -1200, decimals: 0 })
    expect(cellNumber('-3.50')).toEqual({ value: -3.5, decimals: 2 })
    expect(cellNumber('RM 1,000.00')).toEqual({ value: 1000, decimals: 2 })
    expect(cellNumber('-')).toEqual({ value: 0, decimals: 0 })
    expect(cellNumber('—')).toEqual({ value: 0, decimals: 0 })
  })

  it('leaves text, percentages and malformed figures alone', () => {
    for (const cell of ['Net profit', '45%', '12,34', '(1,200', '', 'Note 3', '1.2.3']) {
      expect(cellNumber(cell)).toBeNull()
    }
  })
})

describe('checkTableSums', () => {
  it('finds nothing wrong in a statement that adds up', () => {
    expect(check(EQUITY('59,050'))).toEqual([])
    expect(check(BALANCE)).toEqual([])
  })

  it('flags a total that shows the figure above it instead (finding 1.2)', () => {
    // The row and the column check both find it: reported once.
    expect(check(EQUITY('60,250'))).toEqual([
      { row: 4, col: 4, kind: 'row', found: 60250, expected: 59050 },
    ])
  })

  it('flags a Total row that does not add up down its column', () => {
    const issues = check(
      BALANCE.replace('Total current assets & 500', 'Total current assets & 580'),
    )
    expect(issues.map((i) => [i.row, i.col, i.kind])).toContainEqual([6, 1, 'column'])
  })

  it('accepts rounding of half a unit per figure', () => {
    const rounded = BALANCE.replace('Total assets & 2,000', 'Total assets & 2,001')
    expect(check(rounded)).toEqual([])
  })

  it('accepts costs written without brackets under the revenue', () => {
    const latex = String.raw`\begin{tabular}{lrr}
 & 2024 & 2023 \\
Revenue & 1,000 & 900 \\
Cost of sales & 600 & 500 \\
Total gross profit & 400 & 400 \\
\end{tabular}`
    expect(check(latex)).toEqual([])
  })

  it('accepts Qty x Price totals and flags one that is neither', () => {
    const receipt = (total: string) => String.raw`\begin{tabular}{lrrr}
Item & Qty & Price & Total \\
Bread & 2 & 3.50 & ${total} \\
Milk & 1 & 6.90 & 6.90 \\
Eggs & 1 & 5.10 & 5.10 \\
\end{tabular}`
    expect(check(receipt('7.00'))).toEqual([])
    expect(check(receipt('9.00')).map((i) => [i.row, i.col])).toEqual([[1, 3]])
  })

  it('ignores tables with nothing to add up', () => {
    const latex = String.raw`\begin{tabular}{lll}
Name & Role & Year \\
Aina & Director & 2024 \\
Ben & Secretary & 2023 \\
\end{tabular}`
    expect(check(latex)).toEqual([])
  })
})
