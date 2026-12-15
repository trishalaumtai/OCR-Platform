import {
  Eraser,
  FilePlus2,
  FileText,
  FolderOpen,
  Layers,
  LoaderCircle,
  RefreshCw,
  RotateCcw,
  Trash2,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../components/common/buttonStyles'
import { SelectBox } from '../components/exports/SelectBox'
import { ZipExportPanel } from '../components/exports/ZipExportPanel'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { useOcrSession } from '../context/ocrSessionContext'
import { errorText } from '../i18n/i18n'
import {
  ApiError,
  clearBatchHistory,
  listBatches,
  listDocuments,
  retryDocument,
} from '../services/api'
import type { BatchSummary, StoredDocument } from '../types/ocr'
import { batchPart } from '../utils/batchPart'
import { completedIds, pruneSelection } from '../utils/exportOptions'
import { formatBytes, formatDateTime } from '../utils/format'

/** While a document is waiting or processing, the list refreshes this often. */
const REFRESH_WHILE_PROCESSING_MS = 5000

/** A pastel edge on each row, so the list is visibly colour-coded by status. */
const DOCUMENT_ROW_TINT: Record<StoredDocument['status'], string> = {
  queued: 'border-l-sand-mid/70 hover:bg-pastel-sand/20',
  processing: 'border-l-butter-mid hover:bg-pastel-butter/25',
  done: 'border-l-sage-mid hover:bg-pastel-sage/20',
  failed: 'border-l-rose-mid hover:bg-pastel-rose/25',
}

/**
 * My documents: everything this browser processed that the server still keeps, newest first.
 * Each document is deleted automatically when it expires (24 h after upload by default), or at
 * once with Delete. Results are opened on the review page (`/review/{job_id}`).
 */
export function DocumentsPage() {
  const { deleteDocument } = useOcrSession()
  const { t, i18n } = useTranslation()
  const [documents, setDocuments] = useState<StoredDocument[] | null>(null)
  const [batches, setBatches] = useState<BatchSummary[]>([])
  const [retryError, setRetryError] = useState<ApiError | null>(null)
  const [loadError, setLoadError] = useState<ApiError | 'unknown' | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [deletingSelected, setDeletingSelected] = useState(false)
  const [deleteFailed, setDeleteFailed] = useState(false)
  const [clearingBatches, setClearingBatches] = useState(false)
  const [clearFailed, setClearFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  // Documents chosen for a ZIP export (only finished ones; others are ignored).
  const [chosen, setChosen] = useState<Set<string>>(() => new Set())
  const selected = useMemo(() => pruneSelection(chosen, documents ?? []), [chosen, documents])
  const toggle = (jobId: string, on: boolean) => {
    const next = new Set(selected)
    if (on) next.add(jobId)
    else next.delete(jobId)
    setChosen(next)
  }

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([listDocuments(controller.signal), listBatches(controller.signal)]).then(
      ([list, batchList]) => {
        setDocuments(list)
        setBatches(batchList)
        setLoadError(null)
      },
      (err: unknown) => {
        if (!controller.signal.aborted) setLoadError(err instanceof ApiError ? err : 'unknown')
      },
    )
    return () => controller.abort()
  }, [attempt])

  const reload = useCallback(() => setAttempt((n) => n + 1), [])

  /** Removes finished batches from the list; their documents stay below. */
  async function handleClearBatches() {
    if (!window.confirm(t('documents.clearBatchesConfirm'))) return
    setClearingBatches(true)
    setClearFailed(false)
    try {
      await clearBatchHistory()
    } catch {
      setClearFailed(true)
    } finally {
      setClearingBatches(false)
      reload()
    }
  }
  const anyBatchFinished = batches.some((batch) => batch.finished)
  const anyProcessing =
    documents?.some((d) => d.status === 'processing' || d.status === 'queued') ?? false
  useEffect(() => {
    if (!anyProcessing) return
    const timer = setInterval(reload, REFRESH_WHILE_PROCESSING_MS)
    return () => clearInterval(timer)
  }, [anyProcessing, reload])

  async function handleDelete(document: StoredDocument) {
    if (!window.confirm(t('documents.deleteConfirm', { name: document.filename }))) return
    setDeleting(document.job_id)
    setDeleteFailed(false)
    try {
      await deleteDocument(document.job_id)
      setDocuments((list) => list?.filter((d) => d.job_id !== document.job_id) ?? null)
    } catch (err) {
      // Already gone (expired, or deleted in another tab): just refresh the list.
      if (err instanceof ApiError && err.code === 'job_not_found') reload()
      else setDeleteFailed(true)
    } finally {
      setDeleting(null)
    }
  }

  /** Deletes every selected document, one after another; the list is refreshed at the end. */
  async function handleDeleteSelected() {
    const ids = [...selected]
    if (ids.length === 0) return
    if (!window.confirm(t('documents.deleteSelectedConfirm', { count: ids.length }))) return
    setDeletingSelected(true)
    setDeleteFailed(false)
    let failed = false
    for (const id of ids) {
      try {
        await deleteDocument(id)
      } catch (err) {
        // Already gone (expired, or deleted in another tab) is fine.
        if (!(err instanceof ApiError && err.code === 'job_not_found')) failed = true
      }
    }
    setChosen(new Set())
    setDeleteFailed(failed)
    setDeletingSelected(false)
    reload()
  }

  async function handleRetry(document: StoredDocument) {
    setRetryError(null)
    try {
      await retryDocument(document.job_id)
    } catch (err) {
      setRetryError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      reload()
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-4 sm:p-6 lg:p-8">
      <PageHeader
        title={t('documents.title')}
        description={t('documents.description')}
        actions={
          <Link to="/upload" className={PRIMARY_BUTTON}>
            <FilePlus2 className="size-4" aria-hidden /> {t('review.newDocument')}
          </Link>
        }
      />

      {loadError && (
        <Alert variant="error" title={t('documents.loadFailed')}>
          <p>
            {loadError === 'unknown'
              ? t('review.loadFailedBody')
              : errorText(t, i18n.language, loadError)}
          </p>
          <button
            type="button"
            onClick={reload}
            className="mt-2 inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
          >
            <RefreshCw className="size-3.5" aria-hidden /> {t('common.tryAgain')}
          </button>
        </Alert>
      )}
      {retryError && (
        <Alert variant="error" title={t('documents.retryFailed')}>
          {errorText(t, i18n.language, retryError)}
        </Alert>
      )}
      {batches.length > 0 && (
        <Panel
          title={t('documents.batchesTitle')}
          tone="lilac"
          actions={
            anyBatchFinished && (
              <button
                type="button"
                className={SECONDARY_BUTTON}
                disabled={clearingBatches}
                onClick={() => void handleClearBatches()}
                data-testid="clear-batches"
              >
                <Eraser className="size-4" aria-hidden /> {t('documents.clearBatches')}
              </button>
            )
          }
        >
          {clearFailed && (
            <div className="px-5 pt-3">
              <Alert variant="error" title={t('documents.clearBatchesFailed')}>
                {t('documents.deleteFailedBody')}
              </Alert>
            </div>
          )}
          <ul className="divide-y divide-line-soft" data-testid="batch-list">
            {batches.map((batch) => (
              <li
                key={batch.batch_id}
                className="flex flex-wrap items-center gap-x-4 gap-y-2 border-l-4 border-lilac-mid/60 bg-linear-to-r from-pastel-lilac/20 to-transparent px-5 py-3 transition-colors hover:from-pastel-lilac/45"
              >
                <span className="flex size-8 shrink-0 items-center justify-center rounded-[10px] bg-pastel-periwinkle text-periwinkle-ink ring-1 ring-periwinkle-mid/50">
                  <Layers className="size-4" aria-hidden />
                </span>
                <div className="min-w-0 flex-1 basis-48">
                  <p className="text-sm font-bold text-ink">
                    {batchPart(batch)
                      ? t('documents.batchPartName', {
                          ...batchPart(batch),
                          date: formatDateTime(batch.created_at, i18n.language),
                        })
                      : t('documents.batchName', {
                          date: formatDateTime(batch.created_at, i18n.language),
                        })}
                  </p>
                  <p className="text-xs text-body">
                    {t('documents.batchMeta', {
                      done: batch.counts.done,
                      total: Math.max(batch.planned_documents, batch.documents),
                      failed: batch.counts.failed,
                      pages: batch.pages,
                    })}
                  </p>
                </div>
                <Link to={`/batches/${batch.batch_id}`} className={SECONDARY_BUTTON}>
                  {t('documents.openBatch')}
                </Link>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {documents !== null && documents.length > 0 && (
        <ZipExportPanel documents={documents} selected={selected} onSelectedChange={setChosen} />
      )}
      {deleteFailed && (
        <Alert variant="error" title={t('documents.deleteFailed')}>
          {t('documents.deleteFailedBody')}
        </Alert>
      )}

      <Panel className="overflow-hidden">
        <div aria-hidden className="strip-hues h-1.5" />
        {documents === null ? (
          !loadError && (
            <div className="flex justify-center p-12" role="status">
              <LoaderCircle className="size-7 animate-spin text-bronze" aria-hidden />
              <span className="sr-only">{t('common.loading')}</span>
            </div>
          )
        ) : documents.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
            <span className="mb-1 flex size-16 items-center justify-center rounded-full bg-linear-to-br from-pastel-sand via-pastel-peach to-pastel-lilac text-bronze shadow-soft-sm ring-1 ring-white/80">
              <FolderOpen className="size-8" aria-hidden />
            </span>
            <p className="text-base font-bold text-ink">{t('documents.emptyTitle')}</p>
            <p className="max-w-sm text-sm text-body">{t('documents.emptyBody')}</p>
          </div>
        ) : (
          <>
            <div
              className="flex flex-wrap items-center gap-3 border-b border-line-soft bg-linear-to-r from-pastel-sky/45 via-pastel-lilac/25 to-transparent px-5 py-3"
              data-testid="selection-bar"
            >
              <button
                type="button"
                className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
                disabled={completedIds(documents).length === 0 || deletingSelected}
                onClick={() =>
                  setChosen(
                    selected.size === completedIds(documents).length
                      ? new Set()
                      : new Set(completedIds(documents)),
                  )
                }
              >
                {selected.size > 0 && selected.size === completedIds(documents).length
                  ? t('documents.clearSelection')
                  : t('documents.selectAll')}
              </button>
              <button
                type="button"
                className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
                disabled={selected.size === 0 || deletingSelected}
                aria-busy={deletingSelected}
                onClick={() => void handleDeleteSelected()}
              >
                {deletingSelected ? (
                  <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
                ) : (
                  <Trash2 className="size-3.5" aria-hidden />
                )}
                {t('documents.deleteSelected', { count: selected.size })}
              </button>
            </div>
            <ul className="divide-y divide-line-soft" aria-label={t('documents.title')}>
              {documents.map((document) => (
                <li
                  key={document.job_id}
                  className={`flex flex-wrap items-center gap-x-4 gap-y-2 border-l-4 px-5 py-3.5 transition-colors ${DOCUMENT_ROW_TINT[document.status]}`}
                >
                  <SelectBox
                    document={document}
                    checked={selected.has(document.job_id)}
                    onChange={(on) => toggle(document.job_id, on)}
                  />
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-[10px] bg-pastel-sky text-sky-ink ring-1 ring-sky-mid/50">
                    <FileText className="size-4" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-bold text-ink">{document.filename}</p>
                    <p className="text-xs text-body">
                      {t('documents.meta', {
                        created: formatDateTime(document.created_at, i18n.language),
                        size: formatBytes(document.size_bytes),
                      })}
                      {' · '}
                      {t('documents.expiresOn', {
                        date: formatDateTime(document.expires_at, i18n.language),
                      })}
                    </p>
                  </div>
                  <StatusBadge document={document} />
                  <div className="flex shrink-0 flex-wrap gap-2">
                    {document.status !== 'failed' && (
                      <Link to={`/review/${document.job_id}`} className={SECONDARY_BUTTON}>
                        {t('documents.open')}
                      </Link>
                    )}
                    {document.status === 'failed' && document.retryable && (
                      <button
                        type="button"
                        onClick={() => void handleRetry(document)}
                        aria-label={t('batchPage.retryNamed', { name: document.filename })}
                        className={SECONDARY_BUTTON}
                      >
                        <RotateCcw className="size-4" aria-hidden /> {t('common.tryAgain')}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleDelete(document)}
                      disabled={deleting === document.job_id}
                      aria-label={t('documents.deleteNamed', { name: document.filename })}
                      className={`${SECONDARY_BUTTON} hover:border-rose-mid/60 hover:bg-pastel-rose hover:text-rose-ink`}
                    >
                      <Trash2 className="size-4" aria-hidden /> {t('documents.delete')}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </Panel>
    </div>
  )
}

function StatusBadge({ document }: { document: StoredDocument }) {
  const { t } = useTranslation()
  const style = {
    queued: 'bg-pastel-sand text-sand-ink ring-sand-mid/60',
    processing: 'bg-pastel-butter text-butter-ink ring-butter-mid/70',
    done: 'bg-pastel-sage text-sage-ink ring-sage-mid/60',
    failed: 'bg-pastel-rose text-rose-ink ring-rose-mid/60',
  }[document.status]
  return (
    <span className={`rounded-full px-2.5 py-1 text-xs font-bold ring-1 ${style}`}>
      {t(`documents.status.${document.status}`)}
    </span>
  )
}
