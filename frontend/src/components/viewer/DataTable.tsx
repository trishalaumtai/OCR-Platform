import { padRows } from '../../utils/latexTable'

/**
 * A simple HTML table; the first row is treated as the header. Rows with missing cells are padded
 * so columns stay aligned, and a table with only a header row still renders.
 */
export function DataTable({ rows }: { rows: string[][] }) {
  if (rows.length === 0) return null
  const [header, ...body] = padRows(rows)
  return (
    <div className="overflow-x-auto rounded-lg border border-stone-200">
      <table className="min-w-full border-collapse text-sm">
        <thead>
          <tr>
            {header.map((cell, i) => (
              <th
                key={i}
                scope="col"
                className="border-b border-stone-200 bg-stone-50 px-3 py-2 text-left font-semibold text-stone-800"
              >
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((row, r) => (
            <tr key={r} className="even:bg-stone-50/50">
              {row.map((cell, c) => (
                <td key={c} className="border-t border-stone-100 px-3 py-1.5 text-stone-800">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
