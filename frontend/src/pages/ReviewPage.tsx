import {
  ArrowLeft,
  Eye,
  EyeOff,
  FilePlus2,
  FileSearch,
  LoaderCircle,
  PencilLine,
  Trash2,
  Undo2,
} from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link, Navigate, useNavigate, useParams } from 'react-router'
import { AiToolsPanel } from '../components/ai/AiToolsPanel'
import { Alert } from '../components/common/Alert'
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../components/common/buttonStyles'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { BoundingBoxOverlay } from '../components/viewer/BoundingBoxOverlay'
import { DocumentPreview } from '../components/viewer/DocumentPreview'
import { ExportMenu } from '../components/viewer/ExportMenu'
import { KeyInformationView } from '../components/viewer/KeyInformationView'
import { LEGEND } from '../components/viewer/elementStyles'
import { PageNavigator, type PageStatus } from '../components/viewer/PageNavigator'
import { PageResult } from '../components/viewer/PageResult'
import { RawJsonPanel } from '../components/viewer/RawJsonPanel'
import { ResultSummary } from '../components/viewer/ResultSummary'
import { TablesView } from '../components/viewer/TablesView'
import { TextView } from '../components/viewer/TextView'
import { WarningsList } from '../components/viewer/WarningsList'
import { useOcrSession } from '../context/ocrSessionContext'
import { useAiTasks, useAssistantStatus } from '../hooks/useAiTasks'
import { useOcrCapabilities } from '../hooks/useOcrCapabilities'
import { errorText } from '../i18n/i18n'
import { ApiError } from '../services/api'
import type { ResultView } from '../types/ocr'
import { applyEdits } from '../utils/edits'
import { resultViews, viewOrDefault } from '../utils/fields'
import { formatDateTime } from '../utils/format'
import { pageAt, pagesNeedingAttention, sortWarnings, totalPages } from '../utils/resultPages'

/** Each result view has its own pastel when active, so the workspace is easy to navigate. */
const TAB_TONES: Record<ResultView, string> = {
  document: 'bg-pastel-peach text-peach-ink ring-1 ring-peach-mid/60 shadow-soft-sm',
  text: 'bg-pastel-sky text-sky-ink ring-1 ring-sky-mid/60 shadow-soft-sm',
  tables: 'bg-pastel-sage text-sage-ink ring-1 ring-sage-mid/60 shadow-soft-sm',
  fields: 'bg-pastel-lilac text-lilac-ink ring-1 ring-lilac-mid/60 shadow-soft-sm',
}

/**
 * The review workspace: the original document on the left, the OCR result on the right
 * (stacked on small screens).
 *
 * One page index drives both sides, so the preview and the result always show the same page.
 * Each recognised element has a box on the preview; selecting either the box or the text block
 * highlights both. The result opens on the view that matches the client's goal, and technical
 * metadata (plus the raw JSON) appears only with "Technical details" on, which is offered only when
 * the backend has expert mode enabled (development), not to clients.
 *
 * Corrections: the reviewer can correct any text block. Corrections live in the session (`edits`)
 * and are applied to a separate "reviewed" copy of the result, which every view and export uses;
 * the original OCR output is never changed. They are saved to the server with the document.
 *
 * The URL names the document (`/review/{job_id}`), so a reload or a link from My documents opens
 * the stored result; plain `/review` shows the current document.
 */
export function ReviewPage() {
  const { file, status, error, response } = useOcrSession()
  const { jobId } = useParams()
  const { t, i18n } = useTranslation()

  if (jobId && response?.job_id !== jobId && status !== 'processing') {
    return <StoredDocumentLoader key={jobId} jobId={jobId} />
  }
  if (!jobId && response) return <Navigate to={`/review/${response.job_id}`} replace />

  if (!response) {
    if (status === 'processing') {
      return (
        <EmptyState
          icon={
            <span className="flex size-16 items-center justify-center rounded-full bg-linear-to-br from-pastel-butter via-pastel-peach to-pastel-rose text-bronze ring-1 ring-white/80">
              <LoaderCircle className="size-9 animate-spin" aria-hidden />
            </span>
          }
          title={t('review.processingTitle')}
          action="back"
        >
          {t('review.processingBody', { name: file?.name ?? t('review.yourDocument') })}
        </EmptyState>
      )
    }
    if (status === 'failed' && error) {
      return (
        <EmptyState
          icon={
            <span className="flex size-16 items-center justify-center rounded-full bg-linear-to-br from-pastel-rose via-pastel-lilac to-pastel-sky text-rose-ink ring-1 ring-white/80">
              <FileSearch className="size-9" aria-hidden />
            </span>
          }
          title={t('review.failed')}
          action="back"
        >
          {errorText(t, i18n.language, error)}
        </EmptyState>
      )
    }
    return (
      <EmptyState
        icon={
          <span className="flex size-16 items-center justify-center rounded-full bg-linear-to-br from-pastel-sky via-pastel-lilac to-pastel-peach text-bronze ring-1 ring-white/80">
            <FileSearch className="size-9" aria-hidden />
          </span>
        }
        title={t('review.noDocTitle')}
        action="new"
      >
        {t('review.noDocBody')}
      </EmptyState>
    )
  }

  // Keyed by response so the chosen view and details toggle reset for each new result.
  return <ReviewResult key={response.job_id} />
}

/** Opens a stored document named in the URL (after a reload, or from My documents). */
function StoredDocumentLoader({ jobId }: { jobId: string }) {
  const { openDocument } = useOcrSession()
  const { capabilities, error: capabilitiesError } = useOcrCapabilities()
  const { t, i18n } = useTranslation()
  const [failure, setFailure] = useState<ApiError | 'unknown' | null>(null)
  // Wait for the goals (for the goal's name and default view), unless they cannot be loaded.
  const ready = capabilities !== null || capabilitiesError !== null

  useEffect(() => {
    if (!ready) return
    const controller = new AbortController()
    openDocument(jobId, capabilities, controller.signal).catch((err: unknown) => {
      if (!controller.signal.aborted) setFailure(err instanceof ApiError ? err : 'unknown')
    })
    return () => controller.abort()
  }, [jobId, ready, capabilities, openDocument])

  if (failure) {
    const gone = failure !== 'unknown' && failure.code === 'job_not_found'
    return (
      <EmptyState
        icon={
          <span className="flex size-16 items-center justify-center rounded-full bg-linear-to-br from-pastel-sand via-pastel-peach to-pastel-rose text-bronze ring-1 ring-white/80">
            <FileSearch className="size-9" aria-hidden />
          </span>
        }
        title={gone ? t('review.goneTitle') : t('review.loadFailed')}
        action="new"
      >
        {gone
          ? t('review.goneBody')
          : failure === 'unknown'
            ? t('review.loadFailedBody')
            : errorText(t, i18n.language, failure)}
      </EmptyState>
    )
  }
  return (
    <div className="flex h-full items-center justify-center p-16" role="status">
      <LoaderCircle className="size-8 animate-spin text-bronze" aria-hidden />
      <span className="sr-only">{t('review.loading')}</span>
    </div>
  )
}

function ReviewResult() {
  const {
    file,
    response,
    correctionsSync,
    deleteDocument,
    responseGoal: goal,
    edits,
    editElement,
    revertElement,
    revertAllEdits,
    reviewPage: pageIndex,
    setReviewPage,
    setFields,
  } = useOcrSession()
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const assistant = useAssistantStatus()
  const aiTasks = useAiTasks(response?.job_id ?? '')
  const { capabilities } = useOcrCapabilities()
  const [deleting, setDeleting] = useState(false)
  const [deleteFailed, setDeleteFailed] = useState(false)
  const [view, setView] = useState<ResultView>(goal?.result_view ?? 'document')
  const [showDetails, setShowDetails] = useState(false)
  const [showBoxes, setShowBoxes] = useState(true)
  const [selected, setSelected] = useState<number | null>(null)
  const [hovered, setHovered] = useState<number | null>(null)

  const result = response?.result
  const warnings = useMemo(() => sortWarnings(result?.warnings ?? []), [result])
  const reviewed = useMemo(() => (result ? applyEdits(result, edits) : null), [result, edits])
  if (!response || !result || !reviewed) return null

  // Tables only when there is a table; Key information once it has been extracted.
  const views = resultViews(result, response.fields)
  const activeView = viewOrDefault(view, views)
  const jobId = response.job_id

  const editCount = Object.keys(edits).length
  const technicalAvailable = capabilities?.expert_mode === true
  const detailsOn = showDetails && technicalAvailable
  const pageCount = totalPages(result)
  const page = pageAt(reviewed, pageIndex)
  const originalPage = pageAt(result, pageIndex)
  const attention = pagesNeedingAttention(result, warnings)
  const attentionSet = new Set(attention)
  const statusOf = (index: number): PageStatus => pageAt(result, index)?.quality ?? 'missing'

  async function handleDelete() {
    if (
      !response ||
      !window.confirm(t('documents.deleteConfirm', { name: response.uploaded_file.filename }))
    )
      return
    setDeleting(true)
    setDeleteFailed(false)
    try {
      await deleteDocument(response.job_id)
      navigate('/documents', { replace: true })
    } catch {
      setDeleteFailed(true)
      setDeleting(false)
    }
  }

  // Changing page clears the selection: element numbers are per page.
  const goToPage = (index: number) => {
    setReviewPage(Math.min(Math.max(index, 0), pageCount - 1))
    setSelected(null)
    setHovered(null)
  }
  // Selecting a box always shows its text block, so switch to the Document view.
  const select = (index: number) => {
    setSelected((current) => (current === index ? null : index))
    setView('document')
  }
  // A page link in Key information or an AI result: show that page (and element) in the preview,
  // without leaving the current view.
  const locate = (index: number, element?: number | null) => {
    goToPage(index)
    if (element !== null && element !== undefined) {
      setShowBoxes(true)
      setSelected(element)
    }
    document
      .getElementById('review-original')
      ?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }

  return (
    <div className="space-y-5 p-4 sm:p-6 lg:p-8">
      <PageHeader
        title={response.uploaded_file.filename}
        description={t('review.description', {
          count: result.page_count,
        })}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/upload" className={SECONDARY_BUTTON}>
              <ArrowLeft className="size-4" aria-hidden /> {t('review.backToUpload')}
            </Link>
            <ExportMenu
              response={response}
              edits={edits}
              goalFormats={goal?.export_formats ?? []}
            />
            <button
              type="button"
              onClick={handleDelete}
              disabled={deleting}
              className={`${SECONDARY_BUTTON} hover:border-rose-mid/60 hover:bg-pastel-rose hover:text-rose-ink`}
            >
              <Trash2 className="size-4" aria-hidden /> {t('documents.delete')}
            </button>
          </div>
        }
      />

      <p className="-mt-3 text-xs text-body">
        {response.expires_at &&
          t('documents.expiresOn', {
            date: formatDateTime(response.expires_at, i18n.language),
          })}
      </p>

      {deleteFailed && (
        <Alert variant="error" title={t('documents.deleteFailed')}>
          {t('documents.deleteFailedBody')}
        </Alert>
      )}

      <WarningsList
        documentWarnings={warnings.document}
        attentionPages={attention}
        currentPage={pageIndex}
        onGoToPage={(index) => {
          goToPage(index)
          setView('document')
        }}
        showDetails={detailsOn}
      />

      {editCount > 0 && (
        <div
          role="status"
          // Text and button side by side from sm up (the text wraps, the button never does).
          className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-panel border border-butter-mid/60 bg-linear-to-r from-pastel-butter/70 via-pastel-peach/40 to-pastel-rose/25 px-4 py-2.5 text-sm text-sand-ink sm:flex-nowrap"
        >
          <PencilLine className="size-4 shrink-0 text-butter-ink" aria-hidden />
          <span className="min-w-0 flex-1">
            <Trans
              i18nKey="review.corrections"
              count={editCount}
              values={{ count: editCount }}
              components={{ strong: <strong /> }}
            />{' '}
            <span className={correctionsSync === 'failed' ? 'font-bold text-rose-ink' : ''}>
              {t(`review.sync.${correctionsSync}`)}
            </span>
          </span>
          <button
            type="button"
            onClick={() => {
              if (window.confirm(t('review.undoAllConfirm'))) revertAllEdits()
            }}
            className="ml-auto inline-flex shrink-0 items-center gap-1 rounded-full px-3 py-1 text-xs font-bold whitespace-nowrap text-sand-ink transition hover:bg-surface"
          >
            <Undo2 className="size-3.5" aria-hidden /> {t('review.undoAll')}
          </button>
        </div>
      )}

      {result.pages.length === 0 ? (
        <Panel>
          <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
            <span className="mb-1 flex size-14 items-center justify-center rounded-full bg-linear-to-br from-pastel-sky via-pastel-lilac to-pastel-rose text-bronze ring-1 ring-white/80">
              <FileSearch className="size-7" aria-hidden />
            </span>
            <p className="text-base font-bold text-ink">{t('review.noPagesTitle')}</p>
            <p className="max-w-sm text-sm text-body">{t('review.noPagesBody')}</p>
          </div>
        </Panel>
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          {/* Left: the original, sticky on desktop so it stays beside the result while scrolling. */}
          <Panel
            id="review-original"
            title={t('review.original')}
            tone="sky"
            className="flex flex-col overflow-hidden lg:sticky lg:top-4"
            actions={
              <button
                type="button"
                onClick={() => setShowBoxes((v) => !v)}
                aria-pressed={showBoxes}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-xs font-bold whitespace-nowrap text-body transition hover:bg-pastel-sky hover:text-sky-ink"
              >
                {showBoxes ? (
                  <EyeOff className="size-3.5" aria-hidden />
                ) : (
                  <Eye className="size-3.5" aria-hidden />
                )}
                {showBoxes ? t('review.hideRegions') : t('review.showRegions')}
              </button>
            }
          >
            <DocumentPreview
              file={file}
              pageIndex={pageIndex}
              onPageChange={goToPage}
              className="h-[55vh] min-h-[320px] lg:h-[calc(100vh-13rem)]"
              renderOverlay={
                showBoxes && page
                  ? () => (
                      <BoundingBoxOverlay
                        elements={page.elements}
                        selectedIndex={selected}
                        hoveredIndex={hovered}
                        onSelect={select}
                        onHover={setHovered}
                      />
                    )
                  : undefined
              }
            />
            {showBoxes && (
              <div className="space-y-1 border-t border-line-soft bg-linear-to-r from-cream/60 via-pastel-sky/25 to-pastel-lilac/25 px-4 py-2.5">
                <ul
                  className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-body"
                  aria-label={t('review.regionColours')}
                >
                  {LEGEND.map((item) => (
                    <li key={item.labelKey} className="flex items-center gap-1.5">
                      <span className={`size-2.5 rounded-sm ${item.swatch}`} aria-hidden />
                      {t(item.labelKey)}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </Panel>

          {/* Right: the result. */}
          <div className="min-w-0 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div
                role="tablist"
                aria-label={t('review.views.label')}
                className="flex max-w-full gap-1 overflow-x-auto rounded-full border border-sand-mid/40 bg-cream/60 p-1 shadow-soft-sm"
              >
                {views.map((id, index) => (
                  <button
                    key={id}
                    id={`result-tab-${id}`}
                    type="button"
                    role="tab"
                    aria-selected={activeView === id}
                    aria-controls="result-view"
                    // Tabs pattern: one Tab stop for the group; arrows, Home and End switch views.
                    tabIndex={activeView === id ? 0 : -1}
                    onClick={() => setView(id)}
                    onKeyDown={(event) => {
                      const last = views.length - 1
                      const next =
                        event.key === 'ArrowRight'
                          ? (index + 1) % views.length
                          : event.key === 'ArrowLeft'
                            ? (index + last) % views.length
                            : event.key === 'Home'
                              ? 0
                              : event.key === 'End'
                                ? last
                                : null
                      if (next === null) return
                      event.preventDefault()
                      setView(views[next])
                      document.getElementById(`result-tab-${views[next]}`)?.focus()
                    }}
                    className={`rounded-full px-3.5 py-1.5 text-sm font-bold whitespace-nowrap transition sm:px-4 ${
                      activeView === id
                        ? TAB_TONES[id]
                        : 'text-body hover:bg-surface hover:text-ink'
                    }`}
                  >
                    {t(`review.views.${id}`)}
                  </button>
                ))}
              </div>
              {technicalAvailable && (
                <label className="flex items-center gap-2 text-xs font-medium text-body">
                  <input
                    type="checkbox"
                    checked={showDetails}
                    onChange={(e) => setShowDetails(e.target.checked)}
                    className="size-3.5 accent-bronze"
                  />
                  {t('review.technicalDetails')}
                </label>
              )}
            </div>

            {detailsOn && (
              <Panel title={t('review.technicalDetails')} tone="lilac">
                <ResultSummary response={response} />
                <p className="px-5 pt-3 text-xs text-body">{t('review.rawNote')}</p>
                <RawJsonPanel
                  label={t('review.rawPage', { page: pageIndex + 1 })}
                  data={originalPage}
                />
                <RawJsonPanel label={t('review.rawAll')} data={result} />
              </Panel>
            )}

            <div role="tabpanel" id="result-view" aria-labelledby={`result-tab-${activeView}`}>
              {activeView === 'document' && (
                <>
                  <PageNavigator
                    pageIndex={pageIndex}
                    pageCount={pageCount}
                    statusOf={statusOf}
                    needsAttention={attentionSet}
                    onChange={goToPage}
                  />
                  <PageResult
                    page={page}
                    pageIndex={pageIndex}
                    warnings={warnings.byPage.get(pageIndex) ?? []}
                    showDetails={detailsOn}
                    selectedIndex={selected}
                    hoveredIndex={hovered}
                    onSelect={showBoxes ? select : undefined}
                    onHover={setHovered}
                    picturesDescribed={response.options.describe_pictures}
                    originalPage={originalPage}
                    edits={edits}
                    onEdit={editElement}
                    onRevert={revertElement}
                  />
                </>
              )}
              {activeView === 'text' && <TextView result={reviewed} correctionCount={editCount} />}
              {activeView === 'tables' && <TablesView result={reviewed} jobId={jobId} />}
              {activeView === 'fields' && response.fields && (
                <KeyInformationView
                  jobId={jobId}
                  fields={response.fields}
                  onFields={(fields) => setFields(jobId, fields)}
                  onLocate={locate}
                  pageCount={pageCount}
                  assistant={assistant}
                  aiTasks={aiTasks}
                />
              )}
            </div>
          </div>
        </div>
      )}

      {/* AI document tools: apart from the OCR result, and from the chat assistant. */}
      {result.pages.length > 0 && (
        <AiToolsPanel
          documentName={response.uploaded_file.filename}
          reviewed={reviewed}
          pageCount={pageCount}
          currentPage={pageIndex}
          assistant={assistant}
          aiTasks={aiTasks}
          editElement={editElement}
          onLocate={locate}
        />
      )}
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
  const { t } = useTranslation()
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 p-16 text-center">
      {icon}
      <h1 className="text-2xl font-extrabold tracking-[-0.02em] text-ink">{title}</h1>
      <p className="text-sm text-body">{children}</p>
      <Link to="/upload" className={`${PRIMARY_BUTTON} mt-2`}>
        {action === 'new' ? (
          <>
            <FilePlus2 className="size-4" aria-hidden /> {t('review.newDocument')}
          </>
        ) : (
          <>
            <ArrowLeft className="size-4" aria-hidden /> {t('review.backToUpload')}
          </>
        )}
      </Link>
    </div>
  )
}
