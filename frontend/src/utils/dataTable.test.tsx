import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { DataTable } from '../components/viewer/DataTable'
import { parseLatexTableGrid } from './latexTable'

describe('DataTable with merged cells', () => {
  it('spans a merged cell over its columns and does not draw the cells it covers', () => {
    const grid = parseLatexTableGrid(
      String.raw`\begin{tabular}{lll} Item & Qty & Price \\ Pen & 2 & 3.00 \\ \multicolumn{2}{r}{Total} & 3.00 \\ \end{tabular}`,
    )!
    const html = renderToStaticMarkup(<DataTable rows={grid.rows} merges={grid.merges} />)
    expect(html).toMatch(/<td colSpan="2"[^>]*>Total<\/td><td[^>]*>3.00<\/td><\/tr>/)
    expect(html.match(/<td/g)).toHaveLength(5) // 3 in the Pen row, 2 in the Total row
  })

  it('keeps every row in the body when a header cell spans down', () => {
    const grid = parseLatexTableGrid(
      String.raw`\begin{tabular}{lll} \multirow{2}{*}{Area} & \multicolumn{2}{c}{Sales} \\ & 2023 & 2024 \\ North & 1 & 2 \\ \end{tabular}`,
    )!
    const html = renderToStaticMarkup(<DataTable rows={grid.rows} merges={grid.merges} />)
    expect(html).not.toContain('<thead>')
    expect(html).toContain('<th scope="col" rowSpan="2"')
    expect(html).toContain('<th scope="colgroup" colSpan="2"')
  })

  it('draws a plain table as before', () => {
    const html = renderToStaticMarkup(
      <DataTable
        rows={[
          ['A', 'B'],
          ['1', '2'],
        ]}
      />,
    )
    expect(html).toContain('<thead>')
    expect(html).not.toMatch(/Span=/)
  })
})
