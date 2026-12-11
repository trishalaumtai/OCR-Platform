import {
  Download,
  FilePlus2,
  FileText,
  LoaderCircle,
  RefreshCw,
  RotateCcw,
  Trash2,
} from 'lucide-react'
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
import { errorText, goalLabel } from '../i18n/i18n'
import {
  ApiError,
  deleteBatch,
  deleteDocument,
  downloadExport,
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
import type { BatchDetail, StoredDocument } from '../types/ocr'
import { pruneSelection } from '../utils/exportOptions'
import { formatBytes, formatDateTime } from '../utils/format'
import { useOcrCapabilities } from '../hooks/useOcrCapabilities'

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
  const { capabilities } = useOcrCapabilities()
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

  async function download(item: StoredDocument) {
    await run(`download:${item.job_id}`, async () => {
      // The full data (JSON) export, made on the server with the saved corrections.
      await downloadExport(item.job_id, 'json')
    })
  }

  if (loadError && !batch) {
    return (
      <div className="mx-auto max-w-5xl space-y-5 p-4 sm:p-6">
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
        <LoaderCircle className="text-brand-500 size-8 animate-spin" aria-hidden />
        <span className="sr-only">{t('common.loading')}</span>
      </div>
    )
  }

  const expected = Math.max(batch.planned_documents, batch.documents)
  const settled = batch.counts.done + batch.counts.failed
  const percent = expected ? Math.round((settled / expected) * 100) : 0
  const goal = capabilities?.goals.find((g) => g.id === batch.goal)
  const notUploaded = uploads?.items.filter((item) => item.state !== 'accepted') ?? []
  const missing = !uploads && !batch.finished && batch.documents < batch.planned_documents

  return (
    <div className="mx-auto max-w-5xl space-y-5 p-4 sm:p-6">
      <PageHeader
        title={t('batchPage.title')}
        description={t('batchPage.description', {
          goal: goal ? goalLabel(t, i18n.language, goal) : batch.goal,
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
              className={`${SECONDARY_BUTTON} hover:border-red-200 hover:text-red-700`}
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

      <Panel>
        <div className="space-y-4 p-5" data-testid="batch-progress">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <p className="text-sm text-stone-700">
              {t('batchPage.totals', {
                documents: batch.documents,
                planned: expected,
                pages: batch.pages,
                size: formatBytes(batch.size_bytes),
              })}
            </p>
            <p className="text-sm font-bold text-stone-800" aria-live="polite">
              {batch.finished
                ? t('batchPage.finished')
                : t('batchPage.progress', { settled, total: expected, percent })}
            </p>
          </div>
          <div
            className="h-2 overflow-hidden rounded-full bg-stone-200"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
            aria-label={t('batchPage.progressLabel')}
          >
            <div
              className="from-brand-400 to-brand-500 h-full rounded-full bg-linear-to-r transition-all"
              style={{ width: `${percent}%` }}
            />
          </div>
          <ul
            className="flex flex-wrap gap-2 text-xs font-semibold"
            aria-label={t('batchPage.countsLabel')}
          >
            {(['queued', 'processing', 'done', 'failed'] as const).map((status) => (
              <li
                key={status}
                className={`rounded-full px-2.5 py-0.5 ${STATUS_STYLE[status]}`}
                data-testid={`count-${status}`}
              >
                {t(`documents.status.${status}`)}: {batch.counts[status]}
              </li>
            ))}
          </ul>
          {missing && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-stone-600">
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
        <Panel title={t('batchPage.uploadsTitle')}>
          <ul className="divide-y divide-stone-100" data-testid="batch-uploads">
            {notUploaded.map((item) => (
              <UploadRow key={item.id} item={item} batchId={batch.batch_id} />
            ))}
          </ul>
          {uploads?.awaitingPasswords && (
            <div className="space-y-2 border-t border-stone-100 px-5 py-3 text-xs text-stone-600">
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

      <Panel title={t('batchPage.documentsTitle')}>
        {batch.items.length === 0 ? (
          <p className="px-5 py-8 text-center text-sm text-stone-500">
            {t('batchPage.noDocumentsYet')}
          </p>
        ) : (
          <ul className="divide-y divide-stone-100" data-testid="batch-documents">
            {batch.items.map((item) => (
              <li
                key={item.job_id}
                className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3"
                data-testid="batch-document"
              >
                <SelectBox
                  document={item}
                  checked={selected.has(item.job_id)}
                  onChange={(on) => toggle(item.job_id, on)}
                />
                <FileText className="text-brand-600 size-5 shrink-0" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-stone-800">{item.filename}</p>
                  <p className="text-xs text-stone-500">
                    {formatBytes(item.size_bytes)}
                    {item.pages ? ` · ${t('batch.pages', { count: item.pages })}` : ''}
                    {item.status === 'failed' && item.error_code
                      ? ` · ${errorText(t, i18n.language, { code: item.error_code, message: t('batchPage.failedGeneric') })}`
                      : ''}
                  </p>
                </div>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${STATUS_STYLE[item.status]}`}
                >
                  {t(`documents.status.${item.status}`)}
                </span>
                <div className="flex shrink-0 flex-wrap gap-2">
                  {item.status === 'done' && (
                    <>
                      <Link to={`/review/${item.job_id}`} className={SECONDARY_BUTTON}>
                        {t('documents.open')}
                      </Link>
                      <button
                        type="button"
                        disabled={busy !== null}
                        onClick={() => void download(item)}
                        className={SECONDARY_BUTTON}
                        aria-label={t('batchPage.downloadNamed', { name: item.filename })}
                      >
                        <Download className="size-4" aria-hidden /> {t('batchPage.download')}
                      </button>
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
                    className={`${SECONDARY_BUTTON} hover:border-red-200 hover:text-red-700`}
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
        className="inline-flex items-center gap-1 text-sm font-medium text-stone-600 hover:underline"
      >
        <RefreshCw className="size-3.5" aria-hidden /> {t('batchPage.refresh')}
      </button>
    </div>
  )
}

const STATUS_STYLE = {
  queued: 'bg-stone-100 text-stone-700',
  processing: 'bg-brand-100 text-brand-900',
  done: 'bg-emerald-50 text-emerald-800',
  failed: 'bg-red-50 text-red-800',
} as const

/** A file of this batch that has not been accepted by the server (yet). */
function UploadRow({ item, batchId }: { item: UploadItem; batchId: string }) {
  const { t, i18n } = useTranslation()
  const passwordRetry = canRetryWithPassword(batchId, item)
  return (
    <li
      className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3"
      data-testid="batch-upload"
    >
      <FileText className="size-5 shrink-0 text-stone-400" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold text-stone-800">{item.name}</p>
        <p className="text-xs text-stone-500">
          {formatBytes(item.size)}
          {item.error ? ` · ${errorText(t, i18n.language, item.error)}` : ''}
        </p>
      </div>
      <span
        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
          item.state === 'refused' ? 'bg-red-50 text-red-800' : 'bg-stone-100 text-stone-700'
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
