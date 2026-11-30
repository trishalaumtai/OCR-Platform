import { Sheet } from 'lucide-react'
import type { OcrResult } from '../../types/ocr'
import { collectTables } from '../../utils/resultText'
import { DataTable } from './DataTable'

export function TablesView({ result }: { result: OcrResult }) {
  const tables = collectTables(result)

  if (tables.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 rounded-lg border border-slate-200 bg-white p-10 text-center">
        <Sheet className="size-8 text-slate-300" aria-hidden />
        <p className="text-sm font-medium text-slate-800">No tables were found in this document.</p>
        <p className="text-sm text-slate-500">
          You can still see everything else in the Document view.
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {tables.map((table, i) => (
        <section key={i} className="rounded-lg border border-slate-200 bg-white shadow-xs">
          <header className="border-b border-slate-200 px-4 py-2.5 text-sm">
            <span className="font-semibold">Table {i + 1}</span>
            <span className="text-slate-500"> · page {table.pageNumber}</span>
            {table.caption && <p className="mt-0.5 text-slate-600">{table.caption}</p>}
          </header>
          <div className="p-4">
            {table.rows ? (
              <DataTable rows={table.rows} />
            ) : (
              <>
                <p className="mb-2 text-xs text-slate-500">
                  This table has a complex layout and is shown in its original form.
                </p>
                <pre className="overflow-x-auto rounded bg-slate-50 p-2 font-mono text-xs whitespace-pre-wrap">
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
