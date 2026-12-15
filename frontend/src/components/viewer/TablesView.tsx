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
        <span className="mb-1 flex size-16 items-center justify-center rounded-full bg-linear-to-br from-pastel-sage via-pastel-mint to-pastel-sky text-sage-ink ring-1 ring-white/80">
          <Sheet className="size-8 text-sage-ink" aria-hidden />
        </span>
        <p className="text-base font-bold text-ink">{t('tablesView.emptyTitle')}</p>
        <p className="text-sm text-body">{t('tablesView.emptyBody')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {tables.map((table, i) => (
        <section key={i} className="card">
          <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line bg-linear-to-r from-pastel-sage/40 via-pastel-mint/25 to-transparent px-4 py-3 text-sm">
            <div className="min-w-0">
              <span className="font-bold text-ink">{t('tablesView.table', { number: i + 1 })}</span>
              <span className="text-muted">
                {' · '}
                {t('tablesView.onPage', { page: table.pageNumber })}
              </span>
              {table.caption && <p className="mt-0.5 text-body">{table.caption}</p>}
            </div>
            {table.rows && (
              <button
                type="button"
                onClick={() => void downloadCsv(i + 1)}
                disabled={busy !== null}
                aria-busy={busy === i + 1}
                aria-label={t('tablesView.downloadCsvNamed', { number: i + 1 })}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1.5 text-xs font-bold text-bronze shadow-soft-sm transition hover:border-gold/50 hover:bg-cream disabled:opacity-60"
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
              className="flex items-start gap-1.5 border-b border-rose-mid/60 bg-pastel-rose px-4 py-2 text-xs font-semibold text-rose-ink"
            >
              <CircleAlert className="mt-px size-3.5 shrink-0" aria-hidden /> {failure.text}
            </p>
          )}
          <div className="p-4">
            {table.rows ? (
              <DataTable rows={table.rows} merges={table.merges} />
            ) : (
              <>
                <p className="mb-2 text-xs text-body">{t('elements.tableComplex')}</p>
                <pre className="overflow-x-auto rounded-[14px] bg-cream p-3 font-mono text-xs whitespace-pre-wrap text-body">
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
