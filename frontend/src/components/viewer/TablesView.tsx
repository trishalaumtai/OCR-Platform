import { Download, Sheet } from 'lucide-react'
import { useTranslation } from 'react-i18next'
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
  const { t } = useTranslation()
  const tables = collectTables(result)

  if (tables.length === 0) {
    return (
      <div className="card flex flex-col items-center gap-2 p-10 text-center">
        <Sheet className="size-8 text-stone-300" aria-hidden />
        <p className="text-sm font-medium text-stone-800">{t('tablesView.emptyTitle')}</p>
        <p className="text-sm text-stone-500">{t('tablesView.emptyBody')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {tables.map((table, i) => (
        <section key={i} className="card">
          <header className="flex flex-wrap items-start justify-between gap-2 border-b border-stone-200 px-4 py-2.5 text-sm">
            <div className="min-w-0">
              <span className="font-semibold">{t('tablesView.table', { number: i + 1 })}</span>
              <span className="text-stone-500">
                {' · '}
                {t('tablesView.onPage', { page: table.pageNumber })}
              </span>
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
                <Download className="size-3.5" aria-hidden /> {t('tablesView.downloadCsv')}
              </button>
            )}
          </header>
          <div className="p-4">
            {table.rows ? (
              <DataTable rows={table.rows} />
            ) : (
              <>
                <p className="mb-2 text-xs text-stone-500">{t('elements.tableComplex')}</p>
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
