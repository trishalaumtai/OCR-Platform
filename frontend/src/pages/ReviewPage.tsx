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
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../components/common/buttonStyles'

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
          icon={<LoaderCircle className="text-brand-500 size-10 animate-spin" aria-hidden />}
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
        icon={<FileSearch className="size-10 text-stone-300" aria-hidden />}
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
    <div className="space-y-5 p-4 sm:p-6">
      <PageHeader
        title={response.uploaded_file.filename}
        description={`${goal?.label ?? 'Result'} · ${result.page_count} page${result.page_count === 1 ? '' : 's'}`}
        actions={
          <Link to="/upload" className={SECONDARY_BUTTON}>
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

      <div className="grid gap-5 xl:grid-cols-2">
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
              className="flex gap-1 rounded-full border border-stone-200/70 bg-white p-1 shadow-xs"
            >
              {VIEWS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={view === item.id}
                  onClick={() => setView(item.id)}
                  className={`rounded-full px-4 py-1.5 text-sm font-semibold transition ${
                    view === item.id
                      ? 'from-brand-300 to-brand-500 shadow-brand-500/25 text-brand-950 bg-linear-to-r shadow-md'
                      : 'hover:bg-brand-50 text-stone-600 hover:text-stone-800'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <label className="flex items-center gap-2 text-xs text-stone-600">
              <input
                type="checkbox"
                checked={showDetails}
                onChange={(e) => setShowDetails(e.target.checked)}
                className="accent-brand-600 size-3.5"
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
              <p className="px-4 py-6 text-center text-sm text-stone-500">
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
      <h1 className="text-xl font-extrabold tracking-tight">{title}</h1>
      <p className="text-sm text-stone-600">{children}</p>
      <Link to="/upload" className={`${PRIMARY_BUTTON} mt-2`}>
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
