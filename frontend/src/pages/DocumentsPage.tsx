import { FilePlus2, FileText, FolderOpen, LoaderCircle, RefreshCw, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../components/common/buttonStyles'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { useOcrSession } from '../context/ocrSessionContext'
import { errorText } from '../i18n/i18n'
import { ApiError, listDocuments } from '../services/api'
import type { StoredDocument } from '../types/ocr'
import { formatBytes, formatDateTime } from '../utils/format'

/** While a document is still processing, the list refreshes this often. */
const REFRESH_WHILE_PROCESSING_MS = 5000

/**
 * My documents: everything this browser processed that the server still keeps, newest first.
 * Each document is deleted automatically when it expires (24 h after upload by default), or at
 * once with Delete. Results are opened on the review page (`/review/{job_id}`).
 */
export function DocumentsPage() {
  const { deleteDocument } = useOcrSession()
  const { t, i18n } = useTranslation()
  const [documents, setDocuments] = useState<StoredDocument[] | null>(null)
  const [loadError, setLoadError] = useState<ApiError | 'unknown' | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [deleteFailed, setDeleteFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    listDocuments(controller.signal).then(
      (list) => {
        setDocuments(list)
        setLoadError(null)
      },
      (err: unknown) => {
        if (!controller.signal.aborted) setLoadError(err instanceof ApiError ? err : 'unknown')
      },
    )
    return () => controller.abort()
  }, [attempt])

  const reload = useCallback(() => setAttempt((n) => n + 1), [])
  const anyProcessing = documents?.some((d) => d.status === 'processing') ?? false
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

  return (
    <div className="mx-auto max-w-5xl space-y-5 p-4 sm:p-6">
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
      {deleteFailed && (
        <Alert variant="error" title={t('documents.deleteFailed')}>
          {t('documents.deleteFailedBody')}
        </Alert>
      )}

      <Panel>
        {documents === null ? (
          !loadError && (
            <div className="flex justify-center p-12" role="status">
              <LoaderCircle className="text-brand-500 size-7 animate-spin" aria-hidden />
              <span className="sr-only">{t('common.loading')}</span>
            </div>
          )
        ) : documents.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
            <FolderOpen className="size-9 text-stone-300" aria-hidden />
            <p className="text-sm font-semibold text-stone-800">{t('documents.emptyTitle')}</p>
            <p className="max-w-sm text-sm text-stone-500">{t('documents.emptyBody')}</p>
          </div>
        ) : (
          <ul className="divide-y divide-stone-100" aria-label={t('documents.title')}>
            {documents.map((document) => (
              <li
                key={document.job_id}
                className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5"
              >
                <FileText className="text-brand-600 size-5 shrink-0" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-stone-800">
                    {document.filename}
                  </p>
                  <p className="text-xs text-stone-500">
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
                <div className="flex shrink-0 gap-2">
                  {document.status !== 'failed' && (
                    <Link to={`/review/${document.job_id}`} className={SECONDARY_BUTTON}>
                      {t('documents.open')}
                    </Link>
                  )}
                  <button
                    type="button"
                    onClick={() => void handleDelete(document)}
                    disabled={deleting === document.job_id}
                    aria-label={t('documents.deleteNamed', { name: document.filename })}
                    className={`${SECONDARY_BUTTON} hover:border-red-200 hover:text-red-700`}
                  >
                    <Trash2 className="size-4" aria-hidden /> {t('documents.delete')}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  )
}

function StatusBadge({ document }: { document: StoredDocument }) {
  const { t } = useTranslation()
  const style = {
    processing: 'bg-brand-100 text-brand-900',
    done: 'bg-emerald-50 text-emerald-800',
    failed: 'bg-red-50 text-red-800',
  }[document.status]
  return (
    <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${style}`}>
      {t(`documents.status.${document.status}`)}
      {document.simulated && ` · ${t('documents.sample')}`}
    </span>
  )
}
