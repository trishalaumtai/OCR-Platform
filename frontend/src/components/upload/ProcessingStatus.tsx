import { ArrowRight, RotateCcw } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import type { ProcessingError, ProcessingStatus as Status } from '../../context/ocrSessionContext'
import { errorText } from '../../i18n/i18n'
import { Alert } from '../common/Alert'

interface ProcessingStatusProps {
  status: Status
  /** Set while a long document is processed as a background job. */
  jobStatus?: 'queued' | 'running' | null
  error: ProcessingError | null
  isMock: boolean
  onCancel: () => void
  onRetry: () => void
  onDismiss: () => void
}

/**
 * The status area under the Process button. There is no percentage: neither the upload
 * (fetch has no upload progress) nor the OCR service reports real progress, and a fake
 * one would mislead. An indeterminate bar says "working" honestly.
 */
export function ProcessingStatus({
  status,
  jobStatus = null,
  error,
  isMock,
  onCancel,
  onRetry,
  onDismiss,
}: ProcessingStatusProps) {
  const { t, i18n } = useTranslation()
  if (status === 'processing') {
    return (
      <div className="space-y-2" role="status" aria-live="polite">
        <div className="h-1 overflow-hidden rounded-full bg-stone-200">
          <div className="animate-indeterminate from-brand-400 to-brand-500 h-full w-1/3 rounded-full bg-linear-to-r" />
        </div>
        <div className="flex items-start justify-between gap-3 text-xs text-stone-600">
          <p>
            {jobStatus === 'queued'
              ? t('upload.status.jobQueued')
              : jobStatus === 'running'
                ? t('upload.status.jobRunning')
                : isMock
                  ? t('upload.status.sendingMock')
                  : t('upload.status.sendingLive')}
          </p>
          <button
            type="button"
            onClick={onCancel}
            className="shrink-0 font-medium text-stone-700 hover:text-stone-800 hover:underline"
          >
            {t('common.cancel')}
          </button>
        </div>
      </div>
    )
  }

  if (status === 'failed' && error) {
    return (
      <Alert
        variant="error"
        title={error.simulated ? t('upload.status.failedSimulated') : t('upload.status.failed')}
      >
        <p>{errorText(t, i18n.language, error)}</p>
        <div className="mt-2 flex gap-3">
          {error.retryable ? (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
            >
              <RotateCcw className="size-3.5" aria-hidden /> {t('common.tryAgain')}
            </button>
          ) : (
            <span>{t('upload.status.notRetryable')}</span>
          )}
          <button
            type="button"
            onClick={onDismiss}
            className="ml-auto text-red-700/80 underline-offset-2 hover:underline"
          >
            {t('common.dismiss')}
          </button>
        </div>
      </Alert>
    )
  }

  if (status === 'completed') {
    return (
      <Alert variant="info" title={t('upload.status.processedTitle')}>
        <Link
          to="/review"
          className="inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
        >
          {t('upload.status.viewResult')} <ArrowRight className="size-3.5" aria-hidden />
        </Link>
        <span className="block text-xs">{t('upload.status.processAgainNote')}</span>
      </Alert>
    )
  }

  return null
}
