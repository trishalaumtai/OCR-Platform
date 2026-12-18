import { CircleAlert } from 'lucide-react'
import { padRows, type Merge } from '../../utils/latexTable'

/**
 * A simple HTML table; the first row is treated as the header. Rows with missing cells are padded
 * so columns stay aligned, and a table with only a header row still renders. Merged cells
 * (`merges`, from parseLatexTableGrid) span their columns and rows. `flagged` cells ("row,col" ->
 * a short note for screen readers and the tooltip) are highlighted: a total that does not add up.
 */
export function DataTable({
  rows,
  merges = [],
  flagged,
}: {
  rows: string[][]
  merges?: Merge[]
  flagged?: ReadonlyMap<string, string>
}) {
  if (rows.length === 0) return null
  const padded = padRows(rows)
  // Each merged area: its top-left cell gets the spans, the other cells are not drawn.
  const spans = new Map<string, { colSpan: number; rowSpan: number }>()
  const covered = new Set<string>()
  for (const [r0, c0, r1, c1] of merges) {
    spans.set(`${r0},${c0}`, { colSpan: c1 - c0 + 1, rowSpan: r1 - r0 + 1 })
    for (let r = r0; r <= r1; r++)
      for (let c = c0; c <= c1; c++) if (r !== r0 || c !== c0) covered.add(`${r},${c}`)
  }
  // A cell merged down from the header row would cross thead/tbody: then all rows go in tbody.
  const headerSpansDown = merges.some(([r0, , r1]) => r0 === 0 && r1 > 0)
  const cells = (row: string[], r: number, header: boolean) =>
    row.map((cell, c) => {
      if (covered.has(`${r},${c}`)) return null
      const span = spans.get(`${r},${c}`)
      const spanProps = span
        ? {
            ...(span.colSpan > 1 ? { colSpan: span.colSpan } : {}),
            ...(span.rowSpan > 1 ? { rowSpan: span.rowSpan } : {}),
          }
        : {}
      return header ? (
        <th
          key={c}
          scope={span && span.colSpan > 1 ? 'colgroup' : 'col'}
          {...spanProps}
          className="border-line bg-cream text-ink border-b px-3 py-2 text-left font-bold"
        >
          {cell}
        </th>
      ) : (
        <td
          key={c}
          {...spanProps}
          title={flagged?.get(`${r},${c}`)}
          data-flagged={flagged?.has(`${r},${c}`) || undefined}
          className={`border-line-soft text-body border-t px-3 py-1.5 ${span ? 'border-x-line-soft border-x text-center align-middle' : ''} ${flagged?.has(`${r},${c}`) ? 'bg-pastel-butter text-butter-ink ring-butter-mid font-bold ring-2 ring-inset' : ''}`}
        >
          {flagged?.has(`${r},${c}`) && (
            <CircleAlert className="mr-1 inline size-3.5 align-[-2px]" aria-hidden />
          )}
          {cell}
          {flagged?.has(`${r},${c}`) && (
            <span className="sr-only"> ({flagged.get(`${r},${c}`)})</span>
          )}
        </td>
      )
    })
  const [header, ...body] = padded
  return (
    <div className="rounded-panel border-line overflow-x-auto border">
      <table className="min-w-full border-collapse text-sm">
        {headerSpansDown ? (
          <tbody>
            {padded.map((row, r) => (
              <tr key={r} className={r > 0 ? 'even:bg-cream/50' : undefined}>
                {cells(row, r, r === 0)}
              </tr>
            ))}
          </tbody>
        ) : (
          <>
            <thead>
              <tr>{cells(header, 0, true)}</tr>
            </thead>
            <tbody>
              {body.map((row, r) => (
                <tr key={r} className="even:bg-cream/50">
                  {cells(row, r + 1, false)}
                </tr>
              ))}
            </tbody>
          </>
        )}
      </table>
    </div>
  )
}
