import { ArrowRight, LoaderCircle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { Alert } from '../components/common/Alert'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { ExpertOptionsPanel } from '../components/upload/ExpertOptionsPanel'
import { FileDropzone } from '../components/upload/FileDropzone'
import { GoalPicker } from '../components/upload/GoalPicker'
import { MockScenarioSelect } from '../components/upload/MockScenarioSelect'
import { SelectedFileCard } from '../components/upload/SelectedFileCard'
import { DocumentPreview } from '../components/viewer/DocumentPreview'
import { useOcrSession } from '../context/ocrSessionContext'
import { useOcrCapabilities } from '../hooks/useOcrCapabilities'
import { ApiError, processDocument } from '../services/api'
import type { ExpertOverrides, ExtractionGoal, MockScenario, OcrCapabilities } from '../types/ocr'
import { fileExtension } from '../utils/format'

interface SubmitError {
  message: string
  simulated: boolean
}

/** Quick client-side check for instant feedback. The backend validates again (and checks file content). */
function validateFile(file: File, capabilities: OcrCapabilities): string | null {
  const extension = fileExtension(file.name)
  if (!capabilities.supported_extensions.includes(extension)) {
    return `This type of file can't be processed. Please choose a PDF or an image (${capabilities.supported_extensions
      .map((e) => e.toUpperCase())
      .join(', ')}).`
  }
  if (file.size === 0) return 'The selected file is empty.'
  if (file.size > capabilities.max_upload_mb * 1024 * 1024) {
    return `The file is larger than the ${capabilities.max_upload_mb} MB limit.`
  }
  return null
}

export function UploadPage() {
  const navigate = useNavigate()
  const { saveResult } = useOcrSession()
  const { capabilities, error: capabilitiesError } = useOcrCapabilities()

  const [file, setFile] = useState<File | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const [goal, setGoal] = useState<ExtractionGoal | null>(null)
  const [expert, setExpert] = useState<ExpertOverrides>({})
  const [mockScenario, setMockScenario] = useState<MockScenario>('standard')
  const [isProcessing, setIsProcessing] = useState(false)
  const [submitError, setSubmitError] = useState<SubmitError | null>(null)

  // Cancel an in-flight request if the user leaves the page.
  const abortRef = useRef<AbortController | null>(null)
  useEffect(() => () => abortRef.current?.abort(), [])

  const selectedGoal = goal ?? capabilities?.default_goal ?? null

  function handleFileSelected(selected: File) {
    if (!capabilities) return
    setSubmitError(null)
    const problem = validateFile(selected, capabilities)
    setFileError(problem)
    setFile(problem ? null : selected)
  }

  async function handleExtract() {
    if (!file || !selectedGoal || !capabilities) return
    const goalInfo = capabilities.goals.find((g) => g.id === selectedGoal)
    if (!goalInfo) return
    setIsProcessing(true)
    setSubmitError(null)
    const controller = new AbortController()
    abortRef.current = controller
    try {
      const response = await processDocument(
        file,
        {
          goal: selectedGoal,
          mockScenario: capabilities.mock_scenarios.length > 0 ? mockScenario : undefined,
          expert: capabilities.expert_mode ? expert : undefined,
        },
        controller.signal,
      )
      saveResult(file, response, goalInfo)
      navigate('/review')
    } catch (error) {
      if (controller.signal.aborted) return
      setSubmitError(
        error instanceof ApiError
          ? { message: error.message, simulated: error.simulated }
          : { message: 'Something went wrong while processing the document.', simulated: false },
      )
    } finally {
      if (!controller.signal.aborted) setIsProcessing(false)
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <PageHeader
        title="New document"
        description="Upload a scan, PDF or photo of a document. We'll work out the best way to read it."
      />

      {capabilitiesError && (
        <Alert variant="error" title="The platform is not available right now">
          {capabilitiesError}
        </Alert>
      )}

      {!capabilities && !capabilitiesError && (
        <p className="flex items-center gap-2 text-sm text-slate-500">
          <LoaderCircle className="size-4 animate-spin" aria-hidden /> Loading…
        </p>
      )}

      {capabilities && selectedGoal && (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
          <div className="space-y-4">
            {file ? (
              <SelectedFileCard
                file={file}
                disabled={isProcessing}
                onRemove={() => {
                  setFile(null)
                  setSubmitError(null)
                }}
              />
            ) : (
              <FileDropzone
                acceptedExtensions={capabilities.supported_extensions}
                maxUploadMb={capabilities.max_upload_mb}
                onFileSelected={handleFileSelected}
              />
            )}
            {fileError && <Alert variant="error">{fileError}</Alert>}
            <Panel title="Preview" className="overflow-hidden">
              <DocumentPreview file={file} />
            </Panel>
          </div>

          <div className="space-y-4">
            <Panel>
              <div className="p-4">
                <GoalPicker
                  goals={capabilities.goals}
                  value={selectedGoal}
                  recommended={capabilities.default_goal}
                  onChange={setGoal}
                  disabled={isProcessing}
                />
              </div>
              <div className="border-t border-slate-200 p-4">
                <button
                  type="button"
                  onClick={handleExtract}
                  disabled={!file || isProcessing}
                  className="flex w-full items-center justify-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white shadow-xs hover:bg-blue-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:bg-slate-300"
                >
                  {isProcessing ? (
                    <>
                      <LoaderCircle className="size-4 animate-spin" aria-hidden /> Reading your
                      document…
                    </>
                  ) : (
                    <>
                      Extract <ArrowRight className="size-4" aria-hidden />
                    </>
                  )}
                </button>
                {!file && (
                  <p className="mt-2 text-center text-xs text-slate-500">Add a document first.</p>
                )}
              </div>
            </Panel>

            {submitError && (
              <Alert
                variant="error"
                title={
                  submitError.simulated
                    ? 'Simulated processing failure'
                    : "We couldn't read this document"
                }
              >
                {submitError.message}
              </Alert>
            )}

            {capabilities.mock_scenarios.length > 0 && (
              <MockScenarioSelect
                scenarios={capabilities.mock_scenarios}
                value={mockScenario}
                onChange={setMockScenario}
                disabled={isProcessing}
              />
            )}
            {capabilities.expert_mode && (
              <ExpertOptionsPanel
                capabilities={capabilities}
                value={expert}
                onChange={setExpert}
                disabled={isProcessing}
              />
            )}
          </div>
        </div>
      )}
    </div>
  )
}
