import { ArrowLeft, FilePlus2, FileSearch, LoaderCircle } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Alert } from '../components/common/Alert'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { DocumentPreview } from '../components/viewer/DocumentPreview'
import { PageResult } from '../components/viewer/PageResult'
import { ResultSummary } from '../components/viewer/ResultSummary'
import { TablesView } from '../components/viewer/TablesView'
import { TextView } from '../components/viewer/TextView'
import { WarningsList } from '../components/viewer/WarningsList'
import { useOcrSession } from '../context/ocrSessionContext'
import type { ResultView } from '../types/ocr'

const VIEWS: { id: ResultView; label: string }[] = [
  { id: 'document', label: 'Document' },
  { id: 'text', label: 'Text' },
  { id: 'tables', label: 'Tables' },
]

/**
 * Original document on the left, the result on the right. The result opens on the view that
 * matches the client's goal. Technical metadata is hidden unless "Technical details" is on.
 * The preview already pages and zooms; the side-by-side viewer with bounding-box overlays
 * and editing comes in Week 2.
 */
export function ReviewPage() {
  const { file, status, error, response } = useOcrSession()

  if (!response) {
    if (status === 'processing') {
      return (
        <EmptyState
          icon={<LoaderCircle className="size-10 animate-spin text-blue-500" aria-hidden />}
          title="Still processing"
          action="back"
        >
          {file?.name ?? 'Your document'} is being processed. The result will appear here when it is
          ready.
        </EmptyState>
      )
    }
    if (status === 'failed' && error) {
      return (
        <EmptyState
          icon={<FileSearch className="size-10 text-red-300" aria-hidden />}
          title={error.simulated ? 'Simulated processing failure' : 'Processing failed'}
          action="back"
        >
          {error.message}
        </EmptyState>
      )
    }
    return (
      <EmptyState
        icon={<FileSearch className="size-10 text-slate-300" aria-hidden />}
        title="No document to review"
        action="new"
      >
        Process a document first; the result will appear here. Results are kept only while this tab
        is open, so refreshing the page clears them.
      </EmptyState>
    )
  }

  // Keyed by response so the chosen view and details toggle reset for each new result.
  return <ReviewResult key={response.result.job_id + response.uploaded_file.filename} />
}

function ReviewResult() {
  const { file, response, responseGoal: goal } = useOcrSession()
  const [view, setView] = useState<ResultView>(goal?.result_view ?? 'document')
  const [showDetails, setShowDetails] = useState(false)
  if (!response) return null
  const { result } = response

  return (
    <div className="space-y-4 p-4 sm:p-6">
      <PageHeader
        title={response.uploaded_file.filename}
        description={`${goal?.label ?? 'Result'} · ${result.page_count} page${result.page_count === 1 ? '' : 's'}`}
        actions={
          <Link
            to="/upload"
            className="inline-flex items-center gap-2 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 shadow-xs hover:bg-slate-50"
          >
            <ArrowLeft className="size-4" aria-hidden /> Back to upload
          </Link>
        }
      />

      {response.simulated && (
        <Alert variant="simulated" title="Simulated result">
          {response.notice}
          {response.mock_scenario && (
            <>
              {' '}
              Scenario: <strong>{response.mock_scenario.replaceAll('_', ' ')}</strong>.
            </>
          )}
        </Alert>
      )}

      <WarningsList warnings={result.warnings} showDetails={showDetails} />

      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title="Original document" className="flex flex-col overflow-hidden">
          <div className="flex-1">
            <DocumentPreview file={file} />
          </div>
        </Panel>

        <div className="space-y-4">
          <div className="flex items-center justify-between gap-3">
            <div
              role="tablist"
              aria-label="Result view"
              className="flex rounded-md border border-slate-200 bg-white p-0.5"
            >
              {VIEWS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={view === item.id}
                  onClick={() => setView(item.id)}
                  className={`rounded px-3 py-1 text-sm font-medium ${
                    view === item.id
                      ? 'bg-blue-50 text-blue-700'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={showDetails}
                onChange={(e) => setShowDetails(e.target.checked)}
                className="size-3.5 accent-blue-600"
              />
              Technical details
            </label>
          </div>

          {showDetails && (
            <Panel title="Technical details">
              <ResultSummary response={response} />
            </Panel>
          )}

          {view === 'document' && result.pages.length === 0 && (
            <Panel>
              <p className="px-4 py-6 text-center text-sm text-slate-500">
                No pages were returned for this document.
              </p>
            </Panel>
          )}
          {view === 'document' &&
            result.pages.map((page) => (
              <PageResult key={page.page_number} page={page} showDetails={showDetails} />
            ))}
          {view === 'text' && <TextView result={result} />}
          {view === 'tables' && <TablesView result={result} />}
        </div>
      </div>
    </div>
  )
}

function EmptyState({
  icon,
  title,
  action,
  children,
}: {
  icon: ReactNode
  title: string
  action: 'new' | 'back'
  children: ReactNode
}) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 p-16 text-center">
      {icon}
      <h1 className="text-base font-semibold">{title}</h1>
      <p className="text-sm text-slate-600">{children}</p>
      <Link
        to="/upload"
        className="mt-2 inline-flex items-center gap-2 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
      >
        {action === 'new' ? (
          <>
            <FilePlus2 className="size-4" aria-hidden /> New document
          </>
        ) : (
          <>
            <ArrowLeft className="size-4" aria-hidden /> Back to upload
          </>
        )}
      </Link>
    </div>
  )
}
