import { ArrowRight, FlaskConical, LoaderCircle, RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON } from '../components/common/buttonStyles'
import { Panel } from '../components/common/Panel'
import { ExpertOptionsPanel } from '../components/upload/ExpertOptionsPanel'
import { FileDropzone } from '../components/upload/FileDropzone'
import { GoalPicker } from '../components/upload/GoalPicker'
import { MockScenarioSelect } from '../components/upload/MockScenarioSelect'
import { ProcessingStatus } from '../components/upload/ProcessingStatus'
import { SelectedFileCard } from '../components/upload/SelectedFileCard'
import { UploadHero } from '../components/upload/UploadHero'
import { DocumentPreview } from '../components/viewer/DocumentPreview'
import { useOcrSession } from '../context/ocrSessionContext'
import { useOcrCapabilities } from '../hooks/useOcrCapabilities'
import { previewKind, validateSelectedFile } from '../utils/fileValidation'

/**
 * Select a document, preview it, choose what you need, process it.
 *
 * The document, settings, status and result live in the OCR session (React context),
 * so they survive a trip to the review page and back. Only the "that file was rejected"
 * message is local to this page.
 */
export function UploadPage() {
  const navigate = useNavigate()
  const session = useOcrSession()
  const { file, status, settings, error, updateSettings } = session
  const { capabilities, error: capabilitiesError, retry } = useOcrCapabilities()
  const [selectionError, setSelectionError] = useState<string | null>(null)

  // Navigate only if the user is still on this page when processing finishes.
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const isProcessing = status === 'processing'
  const editCount = Object.keys(session.edits).length

  /** Corrections belong to the current result: ask before an action would throw them away. */
  function okToDiscardCorrections(): boolean {
    if (editCount === 0) return true
    return window.confirm(
      `You made ${editCount} correction${editCount === 1 ? '' : 's'} to the current result. ` +
        'They will be lost. Export the result first if you want to keep them. Continue?',
    )
  }
  const goalId = settings.goal ?? capabilities?.default_goal ?? null
  const goal = capabilities?.goals.find((g) => g.id === goalId) ?? null

  async function handleFiles(files: File[]) {
    if (!capabilities || isProcessing) return
    if (files.length > 1) {
      setSelectionError('Please select one document at a time.')
      return
    }
    const [candidate] = files
    const problem = await validateSelectedFile(candidate, capabilities)
    // A rejected file never replaces a valid one that is already selected.
    setSelectionError(problem)
    if (!problem && okToDiscardCorrections()) session.selectFile(candidate)
  }

  async function handleProcess() {
    if (!capabilities) return
    if (!file) {
      setSelectionError('Please select a document before processing.')
      return
    }
    if (!okToDiscardCorrections()) return
    const outcome = await session.process(capabilities)
    if (outcome === 'completed' && mounted.current) navigate('/review')
  }

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-4 sm:p-6">
      <UploadHero />

      {capabilitiesError && (
        <Alert variant="error" title="The platform is not available right now">
          <p>{capabilitiesError}</p>
          <button
            type="button"
            onClick={retry}
            className="mt-2 inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
          >
            <RefreshCw className="size-3.5" aria-hidden /> Try again
          </button>
        </Alert>
      )}

      {!capabilities && !capabilitiesError && (
        <p className="flex items-center gap-2 text-sm text-stone-500" role="status">
          <LoaderCircle className="size-4 animate-spin" aria-hidden /> Loading…
        </p>
      )}

      {capabilities && goal && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_380px]">
          {/* Document workspace: the main focus. */}
          <div className="min-w-0 space-y-3">
            {file ? (
              <SelectedFileCard
                file={file}
                acceptedExtensions={capabilities.supported_extensions}
                onReplace={handleFiles}
                onRemove={() => {
                  if (!okToDiscardCorrections()) return
                  setSelectionError(null)
                  session.removeFile()
                }}
                disabled={isProcessing}
              />
            ) : (
              <FileDropzone
                acceptedExtensions={capabilities.supported_extensions}
                maxUploadMb={capabilities.max_upload_mb}
                onFiles={handleFiles}
                disabled={isProcessing}
              />
            )}
            {selectionError && (
              <Alert variant="error" title="This file can't be used">
                {selectionError}
              </Alert>
            )}
            {file && (
              <Panel title="Preview" className="overflow-hidden">
                <DocumentPreview file={file} />
              </Panel>
            )}
          </div>

          {/* Processing settings. */}
          <div className="space-y-4">
            <Panel>
              <div className="p-5">
                <GoalPicker
                  goals={capabilities.goals}
                  value={goal.id}
                  recommended={capabilities.default_goal}
                  onChange={(next) => updateSettings({ goal: next })}
                  disabled={isProcessing}
                />
              </div>
              <div className="space-y-3 border-t border-stone-100 p-5">
                <button
                  type="button"
                  onClick={handleProcess}
                  disabled={!file || isProcessing}
                  aria-disabled={!file || isProcessing}
                  className={`${PRIMARY_BUTTON} w-full py-3`}
                >
                  {isProcessing ? (
                    <>
                      <LoaderCircle className="size-4 animate-spin" aria-hidden /> Processing…
                    </>
                  ) : (
                    <>
                      {status === 'completed' ? 'Process again' : 'Process document'}
                      <ArrowRight className="size-4" aria-hidden />
                    </>
                  )}
                </button>
                {!file && (
                  <p className="text-center text-xs text-stone-500">
                    Please select a document before processing.
                  </p>
                )}
                {capabilities.ocr_mode === 'mock' && (
                  <p className="flex items-start gap-1.5 text-xs text-violet-800">
                    <FlaskConical className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                    Mock mode: the result will be predefined sample data, not text read from your
                    document.
                  </p>
                )}
                <ProcessingStatus
                  status={status}
                  error={error}
                  isMock={capabilities.ocr_mode === 'mock'}
                  onCancel={session.cancel}
                  onRetry={handleProcess}
                  onDismiss={session.dismissError}
                />
              </div>
            </Panel>

            {capabilities.expert_mode && (
              <ExpertOptionsPanel
                capabilities={capabilities}
                value={settings.expert}
                onChange={(expert) => updateSettings({ expert })}
                goal={goal}
                fileKind={file ? previewKind(file.name) : null}
                disabled={isProcessing}
              />
            )}
            {capabilities.mock_scenarios.length > 0 && (
              <MockScenarioSelect
                scenarios={capabilities.mock_scenarios}
                value={settings.mockScenario}
                onChange={(mockScenario) => updateSettings({ mockScenario })}
                disabled={isProcessing}
              />
            )}
          </div>
        </div>
      )}
    </div>
  )
}
