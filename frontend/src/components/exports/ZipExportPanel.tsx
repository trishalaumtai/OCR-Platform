import { CheckSquare, Download, FileArchive, LoaderCircle, Square, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorText } from '../../i18n/i18n'
import {
  ApiError,
  createExport,
  deleteExport,
  downloadExportZip,
  getExport,
  listExports,
} from '../../services/api'
import type { BatchExportFormat, ExportJob, StoredDocument } from '../../types/ocr'
import {
  BATCH_EXPORT_FORMATS,
  completedIds,
  exportActive,
  exportProgress,
  exportProgressText,
  formatName,
} from '../../utils/exportOptions'
import { formatDateTime } from '../../utils/format'
import { Alert } from '../common/Alert'
import { DANGER_BUTTON, PRIMARY_BUTTON, SECONDARY_BUTTON } from '../common/buttonStyles'
import { Panel } from '../common/Panel'

/** How often the list is refreshed while an export is waiting or being built. */
const REFRESH_MS = 2000

/**
 * The user's ZIP exports (only those of one batch when `batchId` is given), refreshed while any is
 * waiting or running. Read from the server, so progress survives a page reload. Exports started
 * here that the filtered list does not include (a selection of a batch's documents, which the
 * server does not file under the batch) are followed one by one until they finish.
 */
function useZipExports(batchId?: string) {
  const [listed, setListed] = useState<ExportJob[] | null>(null)
  const [started, setStarted] = useState<ExportJob[]>([])
  const [loadError, setLoadError] = useState<ApiError | null>(null)
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((n) => n + 1), [])
  const startedRef = useRef(started)
  useEffect(() => {
    startedRef.current = started
  })

  useEffect(() => {
    const controller = new AbortController()
    void (async () => {
      try {
        const list = await listExports(batchId, controller.signal)
        const inList = new Set(list.map((job) => job.export_id))
        const followed = await Promise.all(
          startedRef.current
            .filter((job) => !inList.has(job.export_id))
            .map((job) =>
              exportActive(job)
                ? getExport(job.export_id, controller.signal).catch((err: unknown) =>
                    err instanceof ApiError && err.status === 404 ? null : job,
                  )
                : job,
            ),
        )
        if (controller.signal.aborted) return
        setListed(list)
        setStarted(followed.filter((job): job is ExportJob => job !== null))
        setLoadError(null)
      } catch (err) {
        if (!controller.signal.aborted)
          setLoadError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
      }
    })()
    return () => controller.abort()
  }, [batchId, tick])

  const exports = mergeExports(listed ?? [], started)
  const active = exports.some(exportActive)
  useEffect(() => {
    if (!active) return
    const timer = setInterval(reload, REFRESH_MS)
    return () => clearInterval(timer)
  }, [active, reload])

  const add = useCallback(
    (job: ExportJob) => {
      setStarted((list) => [job, ...list.filter((j) => j.export_id !== job.export_id)])
      reload()
    },
    [reload],
  )
  const forget = useCallback((exportId: string) => {
    setStarted((list) => list.filter((j) => j.export_id !== exportId))
    setListed((list) => list?.filter((j) => j.export_id !== exportId) ?? null)
  }, [])

  return { exports, loaded: listed !== null, loadError, reload, add, forget }
}

function mergeExports(listed: ExportJob[], started: ExportJob[]): ExportJob[] {
  const seen = new Set(listed.map((job) => job.export_id))
  return [...listed, ...started.filter((job) => !seen.has(job.export_id))].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  )
}

interface ZipExportPanelProps {
  /** The documents that can be chosen (their checkboxes live in the page's own list). */
  documents: StoredDocument[]
  selected: ReadonlySet<string>
  onSelectedChange: (selected: Set<string>) => void
  /** Batch page: exports of this batch; a selection of every document becomes a batch export. */
  batchId?: string
  /** Batch page: every document of the batch has finished (so "all of them" means the batch). */
  batchFinished?: boolean
  /**
   * Show the panel's own "Select all completed" button. My documents turns it off: its list already
   * has one beside the checkboxes, and two buttons for the same thing were confusing.
   */
  showSelectAll?: boolean
}

/**
 * "Download several documents as one ZIP": choose a format, start the export (built on the
 * server, in the background), and follow it: "N of M documents", failed and skipped counts, then
 * Download. Each export can be deleted.
 */
export function ZipExportPanel({
  documents,
  selected,
  onSelectedChange,
  batchId,
  batchFinished = false,
  showSelectAll = true,
}: ZipExportPanelProps) {
  const { t, i18n } = useTranslation()
  const formatId = useId()
  const { exports, loaded, loadError, add, forget } = useZipExports(batchId)
  const [format, setFormat] = useState<BatchExportFormat>('docx')
  const [starting, setStarting] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const completed = completedIds(documents)
  const count = selected.size
  const allSelected = completed.length > 0 && completed.every((id) => selected.has(id))

  async function start() {
    if (count === 0 || starting) return
    setStarting(true)
    setError(null)
    try {
      const wholeBatch =
        batchId !== undefined &&
        batchFinished &&
        allSelected &&
        documents.every((d) => d.status === 'done' || d.status === 'failed')
      const job = await createExport(
        wholeBatch && batchId ? { format, batch_id: batchId } : { format, job_ids: [...selected] },
      )
      add(job)
      onSelectedChange(new Set())
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setStarting(false)
    }
  }

  async function act(key: string, action: () => Promise<unknown>) {
    setBusy(key)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Panel title={t('zipExport.title')} tone="mint">
      <div className="space-y-3 p-5" data-testid="zip-export">
        <p className="text-body text-sm">{t('zipExport.description')}</p>
        <div className="flex flex-wrap items-end gap-2">
          {showSelectAll && (
            <button
              type="button"
              onClick={() => onSelectedChange(allSelected ? new Set() : new Set(completed))}
              disabled={completed.length === 0}
              className={`${SECONDARY_BUTTON} px-3 py-1.5 text-xs`}
            >
              {allSelected ? (
                <CheckSquare className="size-3.5" aria-hidden />
              ) : (
                <Square className="size-3.5" aria-hidden />
              )}
              {allSelected ? t('zipExport.clearSelection') : t('zipExport.selectAllCompleted')}
            </button>
          )}
          <div className="flex flex-col gap-1">
            <label htmlFor={formatId} className="text-body text-xs font-bold">
              {t('zipExport.formatLabel')}
            </label>
            <select
              id={formatId}
              value={format}
              onChange={(event) => setFormat(event.target.value as BatchExportFormat)}
              className="border-sand-mid/60 bg-paper text-ink focus-visible:outline-bronze-strong rounded-full border px-3.5 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              {BATCH_EXPORT_FORMATS.map((f) => (
                <option key={f} value={f}>
                  {formatName(t, f)}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            onClick={() => void start()}
            disabled={count === 0 || starting}
            aria-busy={starting}
            className={`${PRIMARY_BUTTON} py-2`}
          >
            {starting ? (
              <LoaderCircle className="size-4 animate-spin" aria-hidden />
            ) : (
              <FileArchive className="size-4" aria-hidden />
            )}
            {t('zipExport.start', { count })}
          </button>
        </div>
        <p className="text-body text-xs" aria-live="polite">
          {count > 0
            ? t('zipExport.selected', { count })
            : completed.length > 0
              ? t('zipExport.selectHint')
              : t('zipExport.noneCompleted')}
        </p>

        {error && (
          <Alert variant="error" title={t('zipExport.actionFailed')}>
            {errorText(t, i18n.language, error)}
          </Alert>
        )}
        {loadError && !loaded && (
          <Alert variant="error" title={t('zipExport.loadFailed')}>
            {errorText(t, i18n.language, loadError)}
          </Alert>
        )}

        {exports.length > 0 && (
          <ul
            className="divide-line-soft rounded-panel border-line divide-y border"
            aria-label={t('zipExport.listLabel')}
            data-testid="zip-export-list"
          >
            {exports.map((job) => (
              <ExportRow
                key={job.export_id}
                job={job}
                busy={busy}
                onDownload={() =>
                  void act(`download:${job.export_id}`, () => downloadExportZip(job.export_id))
                }
                onDelete={() => {
                  if (!window.confirm(t('zipExport.deleteConfirm'))) return
                  void act(`delete:${job.export_id}`, async () => {
                    try {
                      await deleteExport(job.export_id)
                    } catch (err) {
                      // Already gone (expired, or deleted elsewhere): just drop it from the list.
                      if (!(err instanceof ApiError && err.status === 404)) throw err
                    }
                    forget(job.export_id)
                  })
                }}
              />
            ))}
          </ul>
        )}
      </div>
    </Panel>
  )
}

const STATUS_STYLE: Record<ExportJob['status'], string> = {
  queued: 'bg-pastel-sand text-sand-ink ring-sand-mid/60',
  running: 'bg-pastel-butter text-butter-ink ring-butter-mid/70',
  done: 'bg-pastel-sage text-sage-ink ring-sage-mid/60',
  failed: 'bg-pastel-rose text-rose-ink ring-rose-mid/60',
}

function ExportRow({
  job,
  busy,
  onDownload,
  onDelete,
}: {
  job: ExportJob
  busy: string | null
  onDownload: () => void
  onDelete: () => void
}) {
  const { t, i18n } = useTranslation()
  const { handled, total } = exportProgress(job)
  const name = t('zipExport.name', {
    format: formatName(t, job.format),
    date: formatDateTime(job.created_at, i18n.language),
  })
  const downloading = busy === `download:${job.export_id}`
  return (
    <li
      className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3"
      data-testid="zip-export-item"
    >
      <span className="bg-pastel-mint text-mint-ink ring-mint-mid/50 flex size-8 shrink-0 items-center justify-center rounded-[10px] ring-1">
        <FileArchive className="size-4" aria-hidden />
      </span>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-ink text-sm font-bold">{name}</p>
        <p className="text-body text-xs" aria-live="polite">
          {exportProgressText(t, job)}
          {job.status === 'failed' &&
            ` · ${errorText(t, i18n.language, { code: job.error_code ?? 'export_failed', message: t('zipExport.failedGeneric') })}`}
          {job.status === 'done' &&
            ` · ${t('documents.expiresOn', { date: formatDateTime(job.expires_at, i18n.language) })}`}
        </p>
        {exportActive(job) && total > 0 && (
          <div
            className="bg-line-soft h-1.5 max-w-xs overflow-hidden rounded-full"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={total}
            aria-valuenow={handled}
            aria-valuetext={t('zipExport.progress.documents', { handled, count: total })}
            aria-label={t('zipExport.progressLabel', { name })}
          >
            <div
              className="bg-amber h-full rounded-full transition-all"
              style={{ width: `${(handled / total) * 100}%` }}
            />
          </div>
        )}
      </div>
      <span
        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold ring-1 ${STATUS_STYLE[job.status]}`}
      >
        {exportActive(job) && <LoaderCircle className="size-3 animate-spin" aria-hidden />}
        {t(`zipExport.status.${job.status}`)}
      </span>
      <div className="flex shrink-0 gap-2">
        {job.status === 'done' && (
          <button
            type="button"
            onClick={onDownload}
            disabled={busy !== null}
            aria-busy={downloading}
            aria-label={t('zipExport.downloadNamed', { name })}
            className={SECONDARY_BUTTON}
          >
            {downloading ? (
              <LoaderCircle className="size-4 animate-spin" aria-hidden />
            ) : (
              <Download className="size-4" aria-hidden />
            )}{' '}
            {t('zipExport.download')}
          </button>
        )}
        <button
          type="button"
          onClick={onDelete}
          disabled={busy !== null}
          aria-label={t('zipExport.deleteNamed', { name })}
          className={DANGER_BUTTON}
        >
          <Trash2 className="size-4" aria-hidden /> {t('documents.delete')}
        </button>
      </div>
    </li>
  )
}
