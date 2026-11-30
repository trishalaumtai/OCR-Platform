import { FilePlus2, FileSearch } from 'lucide-react'
import { useState } from 'react'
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
 * Page navigation, zoom, bounding-box overlays and editing come in Week 2.
 */
export function ReviewPage() {
  const { file, response, goal } = useOcrSession()
  const [view, setView] = useState<ResultView>(goal?.result_view ?? 'document')
  const [showDetails, setShowDetails] = useState(false)

  if (!response) {
    return (
      <div className="mx-auto flex max-w-md flex-col items-center gap-3 p-16 text-center">
        <FileSearch className="size-10 text-slate-300" aria-hidden />
        <h1 className="text-base font-semibold">No document to review</h1>
        <p className="text-sm text-slate-600">
          Process a document first; the result will appear here.
        </p>
        <Link
          to="/upload"
          className="mt-2 inline-flex items-center gap-2 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
        >
          <FilePlus2 className="size-4" aria-hidden /> New document
        </Link>
      </div>
    )
  }

  const { result } = response

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        title={response.uploaded_file.filename}
        description={`${goal?.label ?? 'Result'} · ${result.page_count} page${result.page_count === 1 ? '' : 's'}`}
        actions={
          <Link
            to="/upload"
            className="inline-flex items-center gap-2 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 shadow-xs hover:bg-slate-50"
          >
            <FilePlus2 className="size-4" aria-hidden /> New document
          </Link>
        }
      />

      {response.simulated && (
        <Alert variant="simulated" title="Simulated result">
          {response.notice}
          {response.mock_scenario && (
            <>
              {' '}
              Scenario: <strong>{response.mock_scenario}</strong>.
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
