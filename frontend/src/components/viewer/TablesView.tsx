import { Download, Sheet } from 'lucide-react'
import type { OcrResult } from '../../types/ocr'
import { downloadFile, exportFilename, rowsToCsv } from '../../utils/exportResult'
import { collectTables } from '../../utils/resultText'
import { DataTable } from './DataTable'

/**
 * Every table in the document, with its caption and a CSV download for each one that could be
 * read as a grid. `result` is the reviewed result, so corrected cells appear here and in the CSV.
 */
export function TablesView({
  result,
  uploadedName,
  simulated,
}: {
  result: OcrResult
  uploadedName: string
  simulated: boolean
}) {
  const tables = collectTables(result)

  if (tables.length === 0) {
    return (
      <div className="card flex flex-col items-center gap-2 p-10 text-center">
        <Sheet className="size-8 text-stone-300" aria-hidden />
        <p className="text-sm font-medium text-stone-800">No tables were found in this document.</p>
        <p className="text-sm text-stone-500">
          You can still see everything else in the Document view.
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {tables.map((table, i) => (
        <section key={i} className="card">
          <header className="flex flex-wrap items-start justify-between gap-2 border-b border-stone-200 px-4 py-2.5 text-sm">
            <div className="min-w-0">
              <span className="font-semibold">Table {i + 1}</span>
              <span className="text-stone-500"> · page {table.pageNumber}</span>
              {table.caption && <p className="mt-0.5 text-stone-600">{table.caption}</p>}
            </div>
            {table.rows && (
              <button
                type="button"
                onClick={() =>
                  downloadFile(
                    exportFilename(uploadedName, 'csv', simulated).replace(
                      /\.csv$/,
                      `-table-${i + 1}.csv`,
                    ),
                    `${rowsToCsv(table.rows!)}\r\n`,
                    'text/csv;charset=utf-8',
                  )
                }
                className="border-brand-200 text-brand-700 hover:bg-brand-50 inline-flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold"
              >
                <Download className="size-3.5" aria-hidden /> Download CSV
              </button>
            )}
          </header>
          <div className="p-4">
            {table.rows ? (
              <DataTable rows={table.rows} />
            ) : (
              <>
                <p className="mb-2 text-xs text-stone-500">
                  This table has a complex layout and is shown in its original form.
                </p>
                <pre className="overflow-x-auto rounded bg-stone-50 p-2 font-mono text-xs whitespace-pre-wrap">
                  {table.latex}
                </pre>
              </>
            )}
          </div>
        </section>
      ))}
    </div>
  )
}
