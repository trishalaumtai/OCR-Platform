import { ArrowRight, FilePlus2, Layers, LoaderCircle, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { BatchBuilder } from '../components/upload/BatchBuilder'
import { ApiError } from '../services/api'
import { startSplitUpload } from '../services/batchUploads'
import { batchTotals, limitsOf, pageProblem, type BatchFile } from '../utils/batchPlan'
import { countPages } from '../utils/pageCount'
import { fileId } from '../utils/fileIdentity'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../components/common/buttonStyles'
import { Panel } from '../components/common/Panel'
import { ExpertOptionsPanel } from '../components/upload/ExpertOptionsPanel'
import { FileDropzone } from '../components/upload/FileDropzone'
import { PdfPasswordField } from '../components/upload/PdfPasswordField'
import { PictureOptionsPanel } from '../components/upload/PictureOptionsPanel'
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
import { FlowSteps } from '../components/common/FlowSteps'
import type { OcrCapabilities } from '../types/ocr'
import { previewKind, validateSelectedFile } from '../utils/fileValidation'
import { randomId } from '../utils/randomId'
import {
  canProcessWith,
  NO_PASSWORD,
  passwordFor,
  passwordReducer,
  passwordToSend,
  showPasswordField,
  withServerError,
} from '../utils/pdfPassword'

/**
 * Select a document, preview it, choose what you need, process it. Or select several documents
 * (a batch): each is checked here (type, size, pages), they share one goal, and they are uploaded
 * and queued on the server, then followed on the batch dashboard (/batches/:id).
 *
 * The single document, settings, status and result live in the OCR session (React context),
 * so they survive a trip to the review page and back. The batch being put together and the
 * "that file was rejected" message are local to this page.
 */
export function UploadPage() {
  const navigate = useNavigate()
  const session = useOcrSession()
  const { file, status, settings, error, updateSettings } = session
  const { capabilities, error: capabilitiesError, retry } = useOcrCapabilities()
  const { t, i18n } = useTranslation()
  const [selectionError, setSelectionError] = useState<Message | null>(null)
  /** Several documents being put together; null in single-document mode. */
  const [batch, setBatch] = useState<BatchFile[] | null>(null)
  const [startingBatch, setStartingBatch] = useState(false)
  const [batchError, setBatchError] = useState<ApiError | null>(null)
  // Password-protected PDFs: kept in this page's memory only (see utils/pdfPassword.ts).
  const [passwordState, dispatchPassword] = useReducer(passwordReducer, NO_PASSWORD)
  /** A password typed but not yet confirmed by the preview (PDF.js), for one file. */
  const [candidate, setCandidate] = useState<{ file: File; password: string } | null>(null)
  const candidatePassword = candidate && candidate.file === file ? candidate.password : null
  // State about another file counts as nothing (a new or removed file forgets the password); a
  // server answer "password required / incorrect" asks for it again.
  const pdfLock = withServerError(passwordFor(passwordState, file), error?.code)
  const onPdfLocked = useCallback(
    (reason: 'password' | 'password_incorrect') => {
      if (!file) return
      setCandidate(null)
      dispatchPassword(
        reason === 'password_incorrect' ? { type: 'incorrect', file } : { type: 'locked', file },
      )
    },
    [file],
  )
  const onPdfOpened = useCallback(
    (password: string | null) => {
      if (!file || !password) return
      setCandidate(null)
      dispatchPassword({ type: 'unlocked', file, password })
    },
    [file],
  )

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
  // No goal is chosen on this page any more (client decision, 14 Dec 2026): every document is
  // processed with the default goal (Editable document, which keeps text, tables, formulas and
  // picture images), and the format is chosen afterwards in the review page's Export menu.
  const goalId = capabilities?.default_goal ?? null
  const goal = capabilities?.goals.find((g) => g.id === goalId) ?? null

  async function handleFiles(files: File[]) {
    if (!capabilities || isProcessing) return
    if (batch !== null || files.length > 1) {
      startOrAddToBatch(files, capabilities)
      return
    }
    const [candidate] = files
    let problem = await validateSelectedFile(candidate, capabilities)
    if (!problem) problem = pageProblem(await countPages(candidate), capabilities)
    // A rejected file never replaces a valid one that is already selected.
    setSelectionError(problem)
    if (!problem && okToDiscardCorrections()) session.selectFile(candidate)
  }

  /** Switch to (or add to) a batch. The single document's previous result is cleared. */
  function startOrAddToBatch(files: File[], caps: OcrCapabilities, keepCurrent = false) {
    if (batch === null) {
      if (!okToDiscardCorrections()) return
      const current = keepCurrent && file ? [file] : []
      session.removeFile()
      setSelectionError(null)
      setBatch([])
      files = [...current, ...files]
    }
    setBatchError(null)
    for (const added of files) void addToBatch(added, caps)
  }

  async function addToBatch(added: File, caps: OcrCapabilities) {
    const id = `${fileId(added)}-${randomId()}`
    const sameFile = (f: BatchFile) =>
      f.file.name === added.name &&
      f.file.size === added.size &&
      f.file.lastModified === added.lastModified
    setBatch((list) =>
      list?.some(sameFile)
        ? list // the same file twice is added once
        : [...(list ?? []), { id, file: added, pages: null, counting: true, problem: null }],
    )
    const problem = await validateSelectedFile(added, caps)
    const pages = problem ? null : await countPages(added)
    setBatch(
      (list) =>
        list?.map((f) =>
          f.id === id
            ? { ...f, counting: false, pages, problem: problem ?? pageProblem(pages, caps) }
            : f,
        ) ?? null,
    )
  }

  async function handleProcessBatch() {
    if (!capabilities || !batch || !goal) return
    setStartingBatch(true)
    setBatchError(null)
    try {
      // Over the batch limits, the selection is sent as several batches, one after another; files
      // that can't be used are left out.
      const { groups } = batchTotals(batch, capabilities)
      const usable = groups.flat()
      if (usable.length === 1) {
        // One document is not a batch: it is processed like a single upload and opens for review.
        const [only] = usable
        setBatch(null)
        session.selectFile(only.file)
        const outcome = await session.process(capabilities)
        if (outcome === 'completed' && mounted.current) navigate('/review')
        return
      }
      const batchId = await startSplitUpload(groups, {
        goal: goal.id,
        fields: goal.id === 'key_information' ? settings.fields : undefined,
        pictures: goal.picture_options ? settings.pictures : undefined,
        concurrency: capabilities.max_concurrent_uploads,
      })
      setBatch(null)
      navigate(groups.length > 1 ? '/documents' : `/batches/${batchId}`)
    } catch (err) {
      setBatchError(err instanceof ApiError ? err : new ApiError(0, 'unexpected', String(err)))
    } finally {
      setStartingBatch(false)
    }
  }

  function chooseMoreFiles(caps: OcrCapabilities) {
    const input = document.createElement('input')
    input.type = 'file'
    input.multiple = true
    input.accept = caps.supported_extensions.map((ext) => `.${ext}`).join(',')
    input.onchange = () => {
      const chosen = Array.from(input.files ?? [])
      if (chosen.length) startOrAddToBatch(chosen, caps, true)
    }
    input.click()
  }

  async function handleProcess() {
    if (!capabilities) return
    if (!file) {
      setSelectionError({ key: 'upload.selectFirst' })
      return
    }
    if (!okToDiscardCorrections()) return
    if (!canProcessWith(pdfLock)) return
    const pdfPassword = passwordToSend(pdfLock, file)
    const outcome = await session.process(capabilities, { pdfPassword })
    // Used once: forget the password as soon as the upload has an answer.
    dispatchPassword({ type: 'uploaded' })
    if (outcome === 'completed' && mounted.current) navigate('/review')
  }

  return (
    <div className="mx-auto max-w-7xl space-y-7 p-4 sm:p-6 lg:p-8">
      <FlowSteps current="upload" />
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
        <p className="text-body flex items-center gap-2 text-sm" role="status">
          <LoaderCircle className="size-4 animate-spin" aria-hidden /> {t('common.loading')}
        </p>
      )}

      {capabilities && goal && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_380px]">
          {/* Document workspace: the main focus. */}
          <div className="min-w-0 space-y-3">
            {batch !== null ? (
              <BatchBuilder
                files={batch}
                capabilities={capabilities}
                fieldRequest={goal.id === 'key_information' ? settings.fields : undefined}
                pictures={goal.picture_options ? settings.pictures : undefined}
                onAdd={(files) => startOrAddToBatch(files, capabilities)}
                onRemove={(id) =>
                  // Removing the last file goes back to the empty upload area (single upload).
                  setBatch((list) => {
                    const rest = list?.filter((f) => f.id !== id) ?? []
                    return rest.length ? rest : null
                  })
                }
                onClear={() => setBatch(null)}
                disabled={startingBatch}
              />
            ) : file ? (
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
                maxFiles={limitsOf(capabilities).maxFiles}
                onFiles={handleFiles}
                disabled={isProcessing}
              />
            )}
            {file && batch === null && (
              <button
                type="button"
                onClick={() => chooseMoreFiles(capabilities)}
                disabled={isProcessing}
                className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
              >
                <FilePlus2 className="size-3.5" aria-hidden /> {t('batch.addMore')}
              </button>
            )}
            {file && batch === null && showPasswordField(pdfLock) && (
              <PdfPasswordField
                fileName={file.name}
                disabled={isProcessing}
                busy={candidatePassword !== null}
                problem={
                  pdfLock.problem === 'incorrect'
                    ? t('pdfPassword.incorrect')
                    : error?.code === 'pdf_password_required'
                      ? t('pdfPassword.required')
                      : null
                }
                onUnlock={(password) => setCandidate({ file, password })}
              />
            )}
            {selectionError && (
              <Alert variant="error" title={t('upload.rejectedTitle')}>
                {translate(t, selectionError)}
              </Alert>
            )}
            <PrivacyNotice retentionHours={capabilities.retention_hours} />
            {file && batch === null && (
              <Panel title={t('upload.preview')} tone="sky" className="overflow-hidden">
                <DocumentPreview
                  file={file}
                  pdfPassword={candidatePassword ?? pdfLock.password}
                  onPdfLocked={onPdfLocked}
                  onPdfOpened={onPdfOpened}
                />
              </Panel>
            )}
          </div>

          {/* Processing settings. */}
          <div className="space-y-4">
            <Panel className="overflow-hidden">
              {/* One thin amber rule, so the action panel is not a plain white card. */}
              <div aria-hidden className="bg-amber h-[3px]" />
              <div className="p-5">
                <p className="text-body text-sm">{t('upload.processHint')}</p>
                {goal.picture_options && (
                  <div className="mt-4">
                    <PictureOptionsPanel
                      value={settings.pictures}
                      onChange={(pictures) => updateSettings({ pictures })}
                      disabled={isProcessing || startingBatch}
                    />
                  </div>
                )}
              </div>
              <div className="border-line-soft space-y-3 border-t p-5">
                {batch !== null ? (
                  <BatchProcessButton
                    files={batch}
                    capabilities={capabilities}
                    starting={startingBatch}
                    onProcess={() => void handleProcessBatch()}
                  />
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={handleProcess}
                      disabled={!file || isProcessing || !canProcessWith(pdfLock)}
                      aria-disabled={!file || isProcessing || !canProcessWith(pdfLock)}
                      className={`${PRIMARY_BUTTON} w-full py-3`}
                      data-testid="process"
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
                      <p className="text-body text-center text-xs">{t('upload.selectFirst')}</p>
                    )}
                    {file && !canProcessWith(pdfLock) && (
                      <p className="text-body text-center text-xs">
                        {t('pdfPassword.unlockFirst')}
                      </p>
                    )}
                  </>
                )}
                {batchError && (
                  <Alert variant="error" title={t('batch.startFailed')}>
                    {errorText(t, i18n.language, batchError)}
                  </Alert>
                )}
                <UsageLine />
                {batch === null && (
                  <ProcessingStatus
                    status={status}
                    jobStatus={session.jobStatus}
                    error={error}
                    onCancel={session.cancel}
                    onRetry={handleProcess}
                    onDismiss={session.dismissError}
                  />
                )}
              </div>
            </Panel>

            {capabilities.expert_mode && batch === null && (
              <ExpertOptionsPanel
                capabilities={capabilities}
                value={settings.expert}
                onChange={(expert) => updateSettings({ expert })}
                goal={goal}
                fileKind={file ? previewKind(file.name) : null}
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
    <p className="text-body text-center text-xs" data-testid="usage-line">
      {t('usage.line', {
        remaining: usage.pages_remaining,
        limit: usage.daily_page_limit,
        time: formatTime(usage.resets_at, i18n.language),
      })}
      {usage.active_jobs > 0 &&
        ` ${t('usage.active', { count: usage.active_jobs, limit: usage.active_job_limit })}`}
      {(usage.queued_jobs ?? 0) > 0 && ` ${t('usage.queued', { count: usage.queued_jobs })}`}
    </p>
  )
}

/**
 * "Process 4 documents": enabled once every page count is read and at least one file can be used.
 * Files that can't be used are skipped; a selection over the batch limits is sent as several batches.
 */
function BatchProcessButton({
  files,
  capabilities,
  starting,
  onProcess,
}: {
  files: BatchFile[]
  capabilities: OcrCapabilities
  starting: boolean
  onProcess: () => void
}) {
  const { t } = useTranslation()
  const totals = batchTotals(files, capabilities)
  const blocked = !totals.ready || starting
  return (
    <>
      <button
        type="button"
        onClick={onProcess}
        disabled={blocked}
        aria-disabled={blocked}
        className={`${PRIMARY_BUTTON} w-full py-3`}
        data-testid="process-batch"
      >
        {starting ? (
          <LoaderCircle className="size-4 animate-spin" aria-hidden />
        ) : (
          <Layers className="size-4" aria-hidden />
        )}
        {t('batch.process', { count: totals.files - totals.invalidFiles })}
      </button>
      <p className="text-body text-center text-xs">
        {files.length === 0
          ? t('batch.empty')
          : totals.counting
            ? t('batch.checkingAll')
            : totals.groups.length === 0
              ? t('batch.nothingUsable')
              : [
                  totals.invalidFiles > 0 && t('batch.skipInvalid', { count: totals.invalidFiles }),
                  totals.groups.length > 1 && t('batch.splitInto', { count: totals.groups.length }),
                ]
                  .filter(Boolean)
                  .join(' ') || t('batch.oneGoal')}
      </p>
    </>
  )
}
