import { CircleAlert, Download, LoaderCircle, Sheet } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useOcrSession } from '../../context/ocrSessionContext'
import { downloadExport } from '../../services/api'
import type { OcrResult } from '../../types/ocr'
import { exportErrorText } from '../../utils/exportOptions'
import { collectTables } from '../../utils/resultText'
import { DataTable } from './DataTable'

/**
 * Every table in the document, with its caption and a CSV download for each one that could be
 * read as a grid. `result` is the reviewed result, so corrected cells appear here; the CSV is made
 * by the server from the saved corrections (pending ones are saved first). Tables are numbered
 * 1, 2, ... in reading order, as the server numbers them (`&table=N`).
 */
export function TablesView({ result, jobId }: { result: OcrResult; jobId: string }) {
  const { t, i18n } = useTranslation()
  const { flushCorrections } = useOcrSession()
  const [busy, setBusy] = useState<number | null>(null)
  const [failure, setFailure] = useState<{ table: number; text: string } | null>(null)
  const tables = collectTables(result)

  async function downloadCsv(table: number) {
    if (busy !== null) return
    setBusy(table)
    setFailure(null)
    try {
      try {
        await flushCorrections()
      } catch {
        setFailure({ table, text: t('export.saveFailed') })
        return
      }
      await downloadExport(jobId, 'csv', table)
    } catch (error) {
      setFailure({ table, text: exportErrorText(t, i18n.language, error) })
    } finally {
      setBusy(null)
    }
  }

  if (tables.length === 0) {
    return (
      <div className="card flex flex-col items-center gap-2 p-10 text-center">
        <span className="bg-pastel-sage text-sage-ink mb-1 flex size-16 items-center justify-center rounded-full ring-1 ring-white/70">
          <Sheet className="text-sage-ink size-8" aria-hidden />
        </span>
        <p className="text-ink text-base font-bold">{t('tablesView.emptyTitle')}</p>
        <p className="text-body text-sm">{t('tablesView.emptyBody')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {tables.map((table, i) => (
        <section key={i} className="card">
          <header className="border-line-soft border-l-sage-mid bg-surface flex flex-wrap items-start justify-between gap-2 border-b border-l-[3px] px-4 py-3 text-sm">
            <div className="min-w-0">
              <span className="text-ink font-bold">{t('tablesView.table', { number: i + 1 })}</span>
              <span className="text-body">
                {' · '}
                {t('tablesView.onPage', { page: table.pageNumber })}
              </span>
              {table.caption && <p className="text-body mt-0.5">{table.caption}</p>}
            </div>
            {table.rows && (
              <button
                type="button"
                onClick={() => void downloadCsv(i + 1)}
                disabled={busy !== null}
                aria-busy={busy === i + 1}
                aria-label={t('tablesView.downloadCsvNamed', { number: i + 1 })}
                className="border-line bg-surface text-bronze shadow-soft-sm hover:border-gold/50 hover:bg-cream inline-flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-bold transition disabled:opacity-60"
              >
                {busy === i + 1 ? (
                  <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
                ) : (
                  <Download className="size-3.5" aria-hidden />
                )}{' '}
                {t('tablesView.downloadCsv')}
              </button>
            )}
          </header>
          {failure?.table === i + 1 && (
            <p
              role="alert"
              className="border-rose-mid/40 bg-wash-rose text-rose-ink flex items-start gap-1.5 border-b px-4 py-2 text-xs font-semibold"
            >
              <CircleAlert className="mt-px size-3.5 shrink-0" aria-hidden /> {failure.text}
            </p>
          )}
          <div className="p-4">
            {table.rows ? (
              <DataTable rows={table.rows} merges={table.merges} />
            ) : (
              <>
                <p className="text-body mb-2 text-xs">{t('elements.tableComplex')}</p>
                <pre className="bg-cream text-body overflow-x-auto rounded-[14px] p-3 font-mono text-xs whitespace-pre-wrap">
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
