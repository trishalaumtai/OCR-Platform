import { FilePlus2, FileText, LoaderCircle, RefreshCw, RotateCcw, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router'
import { Alert } from '../components/common/Alert'
import { SelectBox } from '../components/exports/SelectBox'
import { ZipExportPanel } from '../components/exports/ZipExportPanel'
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../components/common/buttonStyles'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { useAuth } from '../context/authContext'
import { errorText } from '../i18n/i18n'
import {
  ApiError,
  deleteBatch,
  deleteDocument,
  finishBatchUploads,
  getBatch,
  retryDocument,
} from '../services/api'
import {
  canRetryWithPassword,
  retryWithPassword,
  skipLockedFiles,
  useBatchUploads,
  type UploadItem,
} from '../services/batchUploads'
import { PdfPasswordField } from '../components/upload/PdfPasswordField'
import type { BatchDetail } from '../types/ocr'
import { batchPart } from '../utils/batchPart'
import { pruneSelection } from '../utils/exportOptions'
import { formatBytes, formatDateTime } from '../utils/format'

/** How often the dashboard asks the server for progress while documents are waiting or running. */
const REFRESH_MS = 2000

/**
 * The batch dashboard: totals, counts by status, overall progress and every document. A finished
 * document can be opened (or its result downloaded) while the others are still processing; a
 * failed one can be tried again or deleted, and never stops the rest.
 *
 * Everything shown comes from the server (GET /api/ocr/batches/{id}), so a page reload loses
 * nothing that was already uploaded. Results are not part of that answer: each one is fetched only
 * when it is opened or downloaded.
 */
export function BatchPage() {
  const { batchId = '' } = useParams()
  const navigate = useNavigate()
  const { t, i18n } = useTranslation()
  const { refreshUsage } = useAuth()
  const uploads = useBatchUploads(batchId)
  const [batch, setBatch] = useState<BatchDetail | null>(null)
  const [loadError, setLoadError] = useState<ApiError | 'unknown' | null>(null)
  const [actionError, setActionError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((n) => n + 1), [])
  // Documents chosen for a ZIP export. Only finished ones can be chosen; ids of documents that
  // were deleted or are no longer finished are ignored.
  const [chosen, setChosen] = useState<Set<string>>(() => new Set())
  const selected = useMemo(() => pruneSelection(chosen, batch?.items ?? []), [chosen, batch])
  const toggle = (jobId: string, on: boolean) =>
    setChosen(() => {
      const next = new Set(selected)
      if (on) next.add(jobId)
      else next.delete(jobId)
      return next
    })

  useEffect(() => {
    const controller = new AbortController()
    getBatch(batchId, controller.signal).then(
      (detail) => {
        setBatch(detail)
        setLoadError(null)
      },
      (err: unknown) => {
        if (!controller.signal.aborted) setLoadError(err instanceof ApiError ? err : 'unknown')
      },
    )
    return () => controller.abort()
  }, [batchId, tick])

  // Keep refreshing while anything is still on its way: uploading here, waiting or running there.
  const uploading = uploads !== undefined && !uploads.done
  const active =
    batch !== null && (!batch.finished || batch.counts.queued + batch.counts.processing > 0)
  useEffect(() => {
    if (!uploading && !active) return
    const timer = setInterval(reload, REFRESH_MS)
    return () => clearInterval(timer)
  }, [uploading, active, reload])

  // The usage chip (pages today, documents waiting) follows the batch.
  const finished = batch?.finished ?? false
  const lastFinished = useRef(finished)
  useEffect(() => {
    if (finished !== lastFinished.current) void refreshUsage()
    lastFinished.current = finished
  }, [finished, refreshUsage])

  async function run(key: string, action: () => Promise<unknown>) {
    setBusy(key)
    setActionError(null)
    try {
      await action()
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setBusy(null)
      reload()
    }
  }

  if (loadError && !batch) {
    return (
      <div className="mx-auto max-w-5xl space-y-6 p-4 sm:p-6 lg:p-8">
        <PageHeader title={t('batchPage.title')} />
        <Alert variant="error" title={t('batchPage.loadFailed')}>
          <p>
            {loadError === 'unknown'
              ? t('review.loadFailedBody')
              : errorText(t, i18n.language, loadError)}
          </p>
          <Link
            to="/documents"
            className="mt-2 inline-block font-medium underline-offset-2 hover:underline"
          >
            {t('batchPage.backToDocuments')}
          </Link>
        </Alert>
      </div>
    )
  }
  if (!batch) {
    return (
      <div className="flex justify-center p-16" role="status">
        <LoaderCircle className="size-8 animate-spin text-bronze" aria-hidden />
        <span className="sr-only">{t('common.loading')}</span>
      </div>
    )
  }

  const expected = Math.max(batch.planned_documents, batch.documents)
  const settled = batch.counts.done + batch.counts.failed
  const percent = expected ? Math.round((settled / expected) * 100) : 0
  const notUploaded = uploads?.items.filter((item) => item.state !== 'accepted') ?? []
  const missing = !uploads && !batch.finished && batch.documents < batch.planned_documents

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-4 sm:p-6 lg:p-8">
      <PageHeader
        title={
          batchPart(batch)
            ? t('batchPage.partTitle', { ...batchPart(batch) })
            : t('batchPage.title')
        }
        description={t('batchPage.description', {
          date: formatDateTime(batch.created_at, i18n.language),
        })}
        actions={
          <>
            <Link to="/upload" className={PRIMARY_BUTTON}>
              <FilePlus2 className="size-4" aria-hidden /> {t('batchPage.newBatch')}
            </Link>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => {
                if (!window.confirm(t('batchPage.deleteConfirm', { count: batch.documents })))
                  return
                void run('delete-batch', async () => {
                  await deleteBatch(batch.batch_id)
                  navigate('/documents')
                })
              }}
              className={`${SECONDARY_BUTTON} hover:border-rose-mid/60 hover:bg-pastel-rose hover:text-rose-ink`}
            >
              <Trash2 className="size-4" aria-hidden /> {t('batchPage.deleteBatch')}
            </button>
          </>
        }
      />

      {actionError && (
        <Alert variant="error" title={t('batchPage.actionFailed')}>
          {errorText(t, i18n.language, actionError)}
        </Alert>
      )}

      <Panel className="overflow-hidden">
        <div aria-hidden className="h-1.5 bg-pastel-butter" />
        <div className="space-y-4 p-5 sm:p-6" data-testid="batch-progress">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <p className="text-sm text-body">
              {t('batchPage.totals', {
                documents: batch.documents,
                planned: expected,
                pages: batch.pages,
                size: formatBytes(batch.size_bytes),
              })}
            </p>
            <p className="text-sm font-bold text-ink" aria-live="polite">
              {batch.finished
                ? t('batchPage.finished')
                : t('batchPage.progress', { settled, total: expected, percent })}
            </p>
          </div>
          <div
            className="h-2.5 overflow-hidden rounded-full bg-line-soft"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
            aria-label={t('batchPage.progressLabel')}
          >
            <div
              className="h-full rounded-full bg-butter-mid transition-all"
              style={{ width: `${percent}%` }}
            />
          </div>
          <ul
            className="flex flex-wrap gap-2 text-xs font-bold"
            aria-label={t('batchPage.countsLabel')}
          >
            {(['queued', 'processing', 'done', 'failed'] as const).map((status) => (
              <li
                key={status}
                className={`rounded-full px-2.5 py-1 ring-1 ${STATUS_STYLE[status]}`}
                data-testid={`count-${status}`}
              >
                {t(`documents.status.${status}`)}: {batch.counts[status]}
              </li>
            ))}
          </ul>
          {missing && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-body">
              <p>
                {t('batchPage.missingUploads', {
                  count: batch.planned_documents - batch.documents,
                })}
              </p>
              <button
                type="button"
                className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
                onClick={() => void run('finish', () => finishBatchUploads(batch.batch_id))}
              >
                {t('batchPage.markComplete')}
              </button>
            </div>
          )}
        </div>
      </Panel>

      {notUploaded.length > 0 && (
        <Panel title={t('batchPage.uploadsTitle')} tone="butter">
          <ul className="divide-y divide-line-soft" data-testid="batch-uploads">
            {notUploaded.map((item) => (
              <UploadRow key={item.id} item={item} batchId={batch.batch_id} />
            ))}
          </ul>
          {uploads?.awaitingPasswords && (
            <div className="space-y-2 border-t border-line-soft px-5 py-3 text-xs text-body">
              <p>{t('pdfPassword.batchWaiting')}</p>
              <button
                type="button"
                onClick={() => void skipLockedFiles(batch.batch_id)}
                className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
              >
                {t('pdfPassword.batchSkip')}
              </button>
            </div>
          )}
        </Panel>
      )}

      <ZipExportPanel
        documents={batch.items}
        selected={selected}
        onSelectedChange={setChosen}
        batchId={batch.batch_id}
        batchFinished={batch.finished}
      />

      <Panel title={t('batchPage.documentsTitle')} tone="sky">
        {batch.items.length === 0 ? (
          <p className="px-5 py-8 text-center text-sm text-body">{t('batchPage.noDocumentsYet')}</p>
        ) : (
          <ul className="divide-y divide-line-soft" data-testid="batch-documents">
            {batch.items.map((item) => (
              <li
                key={item.job_id}
                className={`flex flex-wrap items-center gap-x-4 gap-y-2 border-l-4 px-5 py-3 transition-colors ${ROW_TINT[item.status]}`}
                data-testid="batch-document"
              >
                <SelectBox
                  document={item}
                  checked={selected.has(item.job_id)}
                  onChange={(on) => toggle(item.job_id, on)}
                />
                <span className="flex size-8 shrink-0 items-center justify-center rounded-[10px] bg-pastel-sky text-sky-ink ring-1 ring-sky-mid/50">
                  <FileText className="size-4" aria-hidden />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-bold text-ink">{item.filename}</p>
                  <p className="text-xs text-body">
                    {formatBytes(item.size_bytes)}
                    {item.pages ? ` Â· ${t('batch.pages', { count: item.pages })}` : ''}
                    {item.status === 'failed' && item.error_code
                      ? ` Â· ${errorText(t, i18n.language, { code: item.error_code, message: t('batchPage.failedGeneric') })}`
                      : ''}
                  </p>
                </div>
                <span
                  className={`rounded-full px-2.5 py-1 text-xs font-bold ring-1 ${STATUS_STYLE[item.status]}`}
                >
                  {t(`documents.status.${item.status}`)}
                </span>
                <div className="flex shrink-0 flex-wrap gap-2">
                  {item.status === 'done' && (
                    <>
                      <Link to={`/review/${item.job_id}`} className={SECONDARY_BUTTON}>
                        {t('documents.open')}
                      </Link>
                    </>
                  )}
                  {item.status === 'failed' && item.retryable && (
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() =>
                        void run(`retry:${item.job_id}`, () => retryDocument(item.job_id))
                      }
                      className={SECONDARY_BUTTON}
                      aria-label={t('batchPage.retryNamed', { name: item.filename })}
                    >
                      <RotateCcw className="size-4" aria-hidden /> {t('common.tryAgain')}
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() => {
                      if (!window.confirm(t('documents.deleteConfirm', { name: item.filename })))
                        return
                      void run(`delete:${item.job_id}`, () => deleteDocument(item.job_id))
                    }}
                    className={`${SECONDARY_BUTTON} hover:border-rose-mid/60 hover:bg-pastel-rose hover:text-rose-ink`}
                    aria-label={t('documents.deleteNamed', { name: item.filename })}
                  >
                    <Trash2 className="size-4" aria-hidden /> {t('documents.delete')}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <button
        type="button"
        onClick={reload}
        className="inline-flex items-center gap-1 text-sm font-bold text-bronze hover:text-ink hover:underline"
      >
        <RefreshCw className="size-3.5" aria-hidden /> {t('batchPage.refresh')}
      </button>
    </div>
  )
}

const STATUS_STYLE = {
  queued: 'bg-pastel-sand text-sand-ink ring-sand-mid/60',
  processing: 'bg-pastel-butter text-butter-ink ring-butter-mid/70',
  done: 'bg-pastel-sage text-sage-ink ring-sage-mid/60',
  failed: 'bg-pastel-rose text-rose-ink ring-rose-mid/60',
} as const

/** A pastel edge per document row, matching its status. */
const ROW_TINT = {
  queued: 'border-l-sand-mid/70 hover:bg-pastel-sand/20',
  processing: 'border-l-butter-mid hover:bg-pastel-butter/25',
  done: 'border-l-sage-mid hover:bg-pastel-sage/20',
  failed: 'border-l-rose-mid hover:bg-pastel-rose/25',
} as const

/** A file of this batch that has not been accepted by the server (yet). */
function UploadRow({ item, batchId }: { item: UploadItem; batchId: string }) {
  const { t, i18n } = useTranslation()
  const passwordRetry = canRetryWithPassword(batchId, item)
  return (
    <li
      className="flex flex-wrap items-center gap-x-4 gap-y-1 border-l-4 border-l-butter-mid/70 px-5 py-3 transition-colors hover:bg-pastel-butter/20"
      data-testid="batch-upload"
    >
      <span className="flex size-8 shrink-0 items-center justify-center rounded-[10px] bg-pastel-butter text-butter-ink ring-1 ring-butter-mid/60">
        <FileText className="size-4" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-bold text-ink">{item.name}</p>
        <p className="text-xs text-body">
          {formatBytes(item.size)}
          {item.error ? ` Â· ${errorText(t, i18n.language, item.error)}` : ''}
        </p>
      </div>
      <span
        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold ring-1 ${
          item.state === 'refused'
            ? 'bg-pastel-rose text-rose-ink ring-rose-mid/60'
            : 'bg-pastel-sand text-sand-ink ring-sand-mid/60'
        }`}
      >
        {item.state === 'uploading' && <LoaderCircle className="size-3 animate-spin" aria-hidden />}
        {t(`batchPage.upload.${item.state}`)}
      </span>
      {passwordRetry && (
        <div className="w-full">
          <PdfPasswordField
            fileName={item.name}
            problem={
              item.error?.code === 'pdf_password_incorrect'
                ? t('pdfPassword.incorrect')
                : t('pdfPassword.required')
            }
            submitLabel={t('pdfPassword.unlockAndUpload')}
            onUnlock={(password) => void retryWithPassword(batchId, item.id, password)}
          />
        </div>
      )}
    </li>
  )
}
