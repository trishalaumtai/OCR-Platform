import { ArrowRight, RotateCcw } from 'lucide-react'
import { Link } from 'react-router'
import type { ProcessingError, ProcessingStatus as Status } from '../../context/ocrSessionContext'
import { Alert } from '../common/Alert'

interface ProcessingStatusProps {
  status: Status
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
  error,
  isMock,
  onCancel,
  onRetry,
  onDismiss,
}: ProcessingStatusProps) {
  if (status === 'processing') {
    return (
      <div className="space-y-2" role="status" aria-live="polite">
        <div className="h-1 overflow-hidden rounded-full bg-stone-200">
          <div className="animate-indeterminate from-brand-400 to-brand-500 h-full w-1/3 rounded-full bg-linear-to-r" />
        </div>
        <div className="flex items-start justify-between gap-3 text-xs text-stone-600">
          <p>
            {isMock
              ? 'Sending your document and preparing a simulated result…'
              : 'Uploading and reading your document. Long documents can take a few minutes.'}
          </p>
          <button
            type="button"
            onClick={onCancel}
            className="shrink-0 font-medium text-stone-700 hover:text-stone-800 hover:underline"
          >
            Cancel
          </button>
        </div>
      </div>
    )
  }

  if (status === 'failed' && error) {
    return (
      <Alert
        variant="error"
        title={
          error.simulated ? 'Simulated processing failure' : "We couldn't process this document"
        }
      >
        <p>{error.message}</p>
        <div className="mt-2 flex gap-3">
          {error.retryable ? (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
            >
              <RotateCcw className="size-3.5" aria-hidden /> Try again
            </button>
          ) : (
            <span>Choose a different file or change the settings, then try again.</span>
          )}
          <button
            type="button"
            onClick={onDismiss}
            className="ml-auto text-red-700/80 underline-offset-2 hover:underline"
          >
            Dismiss
          </button>
        </div>
      </Alert>
    )
  }

  if (status === 'completed') {
    return (
      <Alert variant="info" title="This document has been processed">
        <Link
          to="/review"
          className="inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
        >
          View the result <ArrowRight className="size-3.5" aria-hidden />
        </Link>
        <span className="block text-xs">Processing again replaces the current result.</span>
      </Alert>
    )
  }

  return null
}
