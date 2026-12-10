import { ArrowRight, FlaskConical, LoaderCircle, RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON } from '../components/common/buttonStyles'
import { Panel } from '../components/common/Panel'
import { ExpertOptionsPanel } from '../components/upload/ExpertOptionsPanel'
import { FileDropzone } from '../components/upload/FileDropzone'
import { GoalPicker } from '../components/upload/GoalPicker'
import { MockScenarioSelect } from '../components/upload/MockScenarioSelect'
import { PrivacyNotice } from '../components/upload/PrivacyNotice'
import { ProcessingStatus } from '../components/upload/ProcessingStatus'
import { SelectedFileCard } from '../components/upload/SelectedFileCard'
import { UploadHero } from '../components/upload/UploadHero'
import { DocumentPreview } from '../components/viewer/DocumentPreview'
import { useAuth } from '../context/authContext'
import { formatTime } from '../utils/format'
import { useOcrSession } from '../context/ocrSessionContext'
import { useOcrCapabilities } from '../hooks/useOcrCapabilities'
import { errorText, translate, type Message } from '../i18n/i18n'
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
  const { t, i18n } = useTranslation()
  const [selectionError, setSelectionError] = useState<Message | null>(null)

  // Navigate only if the user is still on this page when processing finishes.
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const isProcessing = status === 'processing'
  /** Corrections are saved with the stored document; ask only if the latest ones did not reach the server. */
  function okToDiscardCorrections(): boolean {
    if (session.correctionsSync === 'saved') return true
    return window.confirm(t('upload.discardConfirm'))
  }
  const goalId = settings.goal ?? capabilities?.default_goal ?? null
  const goal = capabilities?.goals.find((g) => g.id === goalId) ?? null

  async function handleFiles(files: File[]) {
    if (!capabilities || isProcessing) return
    if (files.length > 1) {
      setSelectionError({ key: 'upload.oneAtATime' })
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
      setSelectionError({ key: 'upload.selectFirst' })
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
        <Alert variant="error" title={t('upload.unavailableTitle')}>
          <p>
            {capabilitiesError === 'unknown'
              ? t('upload.loadOptionsFailed')
              : errorText(t, i18n.language, capabilitiesError)}
          </p>
          <button
            type="button"
            onClick={retry}
            className="mt-2 inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline"
          >
            <RefreshCw className="size-3.5" aria-hidden /> {t('common.tryAgain')}
          </button>
        </Alert>
      )}

      {!capabilities && !capabilitiesError && (
        <p className="flex items-center gap-2 text-sm text-stone-500" role="status">
          <LoaderCircle className="size-4 animate-spin" aria-hidden /> {t('common.loading')}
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
              <Alert variant="error" title={t('upload.rejectedTitle')}>
                {translate(t, selectionError)}
              </Alert>
            )}
            <PrivacyNotice retentionHours={capabilities.retention_hours} />
            {file && (
              <Panel title={t('upload.preview')} className="overflow-hidden">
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
                      <LoaderCircle className="size-4 animate-spin" aria-hidden />{' '}
                      {t('upload.processing')}
                    </>
                  ) : (
                    <>
                      {status === 'completed' ? t('upload.processAgain') : t('upload.process')}
                      <ArrowRight className="size-4" aria-hidden />
                    </>
                  )}
                </button>
                {!file && (
                  <p className="text-center text-xs text-stone-500">{t('upload.selectFirst')}</p>
                )}
                <UsageLine />
                {capabilities.ocr_mode === 'mock' && (
                  <p className="flex items-start gap-1.5 text-xs text-violet-800">
                    <FlaskConical className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                    {t('upload.mockNote')}
                  </p>
                )}
                <ProcessingStatus
                  status={status}
                  jobStatus={session.jobStatus}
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

/** Today's allowance under the Process button: pages left, active documents, reset time. */
function UsageLine() {
  const { usage } = useAuth()
  const { t, i18n } = useTranslation()
  if (!usage) return null
  return (
    <p className="text-center text-xs text-stone-600" data-testid="usage-line">
      {t('usage.line', {
        remaining: usage.pages_remaining,
        limit: usage.daily_page_limit,
        time: formatTime(usage.resets_at, i18n.language),
      })}
      {usage.active_jobs > 0 &&
        ` ${t('usage.active', { count: usage.active_jobs, limit: usage.active_job_limit })}`}
    </p>
  )
}
