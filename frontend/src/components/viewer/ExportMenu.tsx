import { Check, ChevronDown, ChevronRight, CircleAlert, Download, LoaderCircle } from 'lucide-react'
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react'
import { useTranslation } from 'react-i18next'
import { useOcrSession } from '../../context/ocrSessionContext'
import { downloadExport } from '../../services/api'
import type { ExportFormat, ProcessDocumentResponse } from '../../types/ocr'
import type { ElementEdits } from '../../utils/edits'
import { countHint, exportCounts, type ExportCounts } from '../../utils/exportCounts'
import { exportErrorText, exportOptions, type ExportOption } from '../../utils/exportOptions'
import {
  EXPORT_STYLES,
  getExportStyle,
  setExportStyle,
  type ExportStyle,
} from '../../utils/exportStyle'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

interface ExportMenuProps {
  response: ProcessDocumentResponse
  edits: ElementEdits
  /** The goal's preferred formats; the first available one is marked "Recommended". */
  goalFormats: ExportFormat[]
}

/**
 * "Export" button with a menu of every format. The server makes each file from the stored result
 * and the saved corrections, so pending corrections are saved first; formats the server cannot make
 * for this document stay in the menu, disabled, with the reason. The eight everyday formats come
 * first; LaTeX and the pictures ZIP sit under "More formats", collapsed
 * until opened (it is a menu item too, so the arrow keys reach it).
 */
export function ExportMenu({ response, edits, goalFormats }: ExportMenuProps) {
  const { t, i18n } = useTranslation()
  const { flushCorrections } = useOcrSession()
  const [open, setOpen] = useState(false)
  const [moreOpen, setMoreOpen] = useState(false)
  const moreId = useId()
  const [lastFile, setLastFile] = useState<string | null>(null)
  const [busy, setBusy] = useState<ExportFormat | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const editCount = Object.keys(edits).length
  const counts = useMemo(() => exportCounts(response.result), [response.result])
  const [style, setStyle] = useState<ExportStyle>(getExportStyle)
  function chooseStyle(next: ExportStyle) {
    setStyle(next)
    setExportStyle(next)
  }

  const options = useMemo(
    () => exportOptions(response.exports, goalFormats),
    [response.exports, goalFormats],
  )
  const mainOptions = options.filter((o) => !o.more)
  const moreOptions = options.filter((o) => o.more)

  // "More formats" starts collapsed each time the menu opens.
  function toggleMenu() {
    setMoreOpen(false)
    setOpen((v) => !v)
  }

  // Close on a click outside or Escape, like any menu.
  useEffect(() => {
    if (!open) return
    const onPointer = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  // Menu keyboard pattern: focus the first format on open; arrows, Home and End move between
  // formats; Tab leaves the menu (and closes it).
  useEffect(() => {
    if (open) menuItems()[0]?.focus()
  }, [open])
  function menuItems() {
    return [
      ...(menuRef.current?.querySelectorAll<HTMLButtonElement>(
        '[role=menuitem], [role=menuitemradio]',
      ) ?? []),
    ]
  }
  function onMenuKeyDown(event: ReactKeyboardEvent) {
    const items = menuItems()
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    const move = (to: number) => {
      event.preventDefault()
      items[(to + items.length) % items.length]?.focus()
    }
    if (event.key === 'ArrowDown') move(index + 1)
    else if (event.key === 'ArrowUp') move(index - 1)
    else if (event.key === 'Home') move(0)
    else if (event.key === 'End') move(items.length - 1)
    else if (event.key === 'Tab') setOpen(false)
  }

  // The "Downloaded" confirmation fades after a few seconds.
  useEffect(() => {
    if (!lastFile) return
    const timer = window.setTimeout(() => setLastFile(null), 4000)
    return () => window.clearTimeout(timer)
  }, [lastFile])

  async function exportAs(format: ExportFormat) {
    const option = options.find((o) => o.format === format)
    if (!option || option.unavailable !== null || busy) return
    setOpen(false)
    setFailure(null)
    setLastFile(null)
    triggerRef.current?.focus()
    setBusy(format)
    try {
      try {
        await flushCorrections()
      } catch {
        setFailure(t('export.saveFailed'))
        return
      }
      setLastFile(await downloadExport(response.job_id, format))
    } catch (error) {
      setFailure(exportErrorText(t, i18n.language, error))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={toggleMenu}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-busy={busy !== null}
        disabled={busy !== null}
        className={SECONDARY_BUTTON}
      >
        {busy ? (
          <>
            <LoaderCircle className="size-4 animate-spin" aria-hidden /> {t('export.preparing')}
          </>
        ) : (
          <>
            <Download className="size-4" aria-hidden /> {t('export.button')}
            <ChevronDown className="size-3.5" aria-hidden />
          </>
        )}
      </button>
      <span role="status" className="sr-only">
        {busy ? t('export.preparing') : lastFile ? t('export.downloaded', { file: lastFile }) : ''}
      </span>
      {failure && !open && (
        <p
          role="alert"
          className="absolute top-full right-0 z-20 mt-1.5 flex w-72 items-start gap-1.5 rounded-panel border border-rose-mid/60 bg-pastel-rose px-3 py-2 text-xs font-semibold text-rose-ink shadow-soft-sm max-sm:fixed max-sm:inset-x-4 max-sm:top-auto max-sm:bottom-4 max-sm:w-auto"
        >
          <CircleAlert className="mt-px size-3.5 shrink-0" aria-hidden /> {failure}
        </p>
      )}
      {lastFile && !open && (
        <p className="absolute top-full right-0 z-20 mt-1.5 flex items-center gap-1 rounded-full bg-pastel-sage px-3 py-1 text-xs font-bold whitespace-nowrap text-sage-ink ring-1 ring-sage-mid/50 shadow-soft-sm max-sm:fixed max-sm:inset-x-4 max-sm:top-auto max-sm:bottom-4 max-sm:justify-center max-sm:whitespace-normal">
          <Check className="size-3.5" aria-hidden /> {t('export.downloaded', { file: lastFile })}
        </p>
      )}
      {open && (
        <div
          ref={menuRef}
          role="menu"
          aria-label={t('export.menuLabel')}
          onKeyDown={onMenuKeyDown}
          // A dropdown on larger screens; a sheet along the bottom on phones, where it would not fit.
          className="absolute top-full right-0 z-20 mt-1.5 max-h-[min(32rem,80vh)] w-80 overflow-y-auto rounded-panel border border-peach-mid/40 bg-surface py-1.5 shadow-soft max-sm:fixed max-sm:inset-x-3 max-sm:top-auto max-sm:bottom-3 max-sm:w-auto"
        >
          <p className="px-4 pt-1 pb-2 text-xs text-body">
            {editCount > 0 ? t('export.includes', { count: editCount }) : t('export.asShown')}
          </p>
          {mainOptions.map((option) => (
            <FormatItem key={option.format} option={option} counts={counts} onChoose={exportAs} />
          ))}
          {moreOptions.length > 0 && (
            <>
              <div role="separator" className="mx-4 my-1 border-t border-line-soft" />
              <button
                type="button"
                role="menuitem"
                tabIndex={-1}
                aria-expanded={moreOpen}
                aria-controls={moreOpen ? moreId : undefined}
                onClick={() => setMoreOpen((v) => !v)}
                onKeyDown={(event) => {
                  if (event.key === 'ArrowRight' && !moreOpen) setMoreOpen(true)
                  else if (event.key === 'ArrowLeft' && moreOpen) setMoreOpen(false)
                }}
                className="hover:bg-pastel-sky/30 focus-visible:bg-pastel-sky/40 flex w-full items-start gap-2 px-4 py-2 text-left outline-none focus-visible:outline-2 focus-visible:outline-bronze"
                data-testid="more-formats"
              >
                <ChevronRight
                  className={`mt-0.5 size-4 shrink-0 text-muted transition-transform ${moreOpen ? 'rotate-90' : ''}`}
                  aria-hidden
                />
                <span className="flex flex-col">
                  <span className="text-sm font-bold text-ink">
                    {t('export.more.label')}
                  </span>
                  <span className="text-xs text-body">{t('export.more.hint')}</span>
                </span>
              </button>
              {moreOpen && (
                <div role="group" id={moreId} aria-label={t('export.more.label')}>
                  {moreOptions.map((option) => (
                    <FormatItem
                      key={option.format}
                      option={option}
                      counts={counts}
                      onChoose={exportAs}
                      indented
                    />
                  ))}
                </div>
              )}
            </>
          )}
          <div role="separator" className="mx-4 my-1 border-t border-line-soft" />
          <div role="group" aria-label={t('export.style.label')} data-testid="export-style">
            <p className="px-4 pt-1 text-xs font-bold text-body">
              {t('export.style.label')}
            </p>
            <div className="flex gap-1 px-3 pt-1 pb-2">
              {EXPORT_STYLES.map((option) => (
                <button
                  key={option}
                  type="button"
                  role="menuitemradio"
                  aria-checked={style === option}
                  tabIndex={-1}
                  title={t(`export.style.${option}Hint`)}
                  onClick={() => chooseStyle(option)}
                  className={`flex-1 rounded-full border px-2.5 py-1 text-xs font-bold outline-none focus-visible:outline-2 focus-visible:outline-bronze ${
                    style === option
                      ? 'border-sky-mid/70 bg-pastel-sky text-sky-ink'
                      : 'border-sand-mid/50 text-body hover:bg-pastel-butter/40'
                  }`}
                >
                  {t(`export.style.${option}`)}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

/** One format of the menu: its name, "Recommended", and its hint or why it is not available. */
function FormatItem({
  option: { format, unavailable, recommended },
  counts,
  onChoose,
  indented = false,
}: {
  option: ExportOption
  counts: ExportCounts
  onChoose: (format: ExportFormat) => Promise<void>
  indented?: boolean
}) {
  const { t } = useTranslation()
  // What the file will hold ("5 tables, one sheet each"), counted from the document itself.
  const counted = unavailable === null ? countHint(format, counts) : null
  return (
    <button
      type="button"
      role="menuitem"
      tabIndex={-1}
      // Unavailable formats stay focusable so screen readers can say why (ARIA menu pattern).
      aria-disabled={unavailable !== null}
      onClick={() => void onChoose(format)}
      className={`hover:bg-pastel-sky/30 focus-visible:bg-pastel-sky/40 flex w-full flex-col items-start py-2 pr-4 text-left outline-none focus-visible:outline-2 focus-visible:outline-bronze aria-disabled:cursor-not-allowed aria-disabled:opacity-60 aria-disabled:hover:bg-transparent ${indented ? 'pl-10' : 'pl-4'}`}
    >
      <span className="flex items-center gap-2 text-sm font-bold text-ink">
        {t(`export.formats.${format}.label`)}
        {recommended && (
          <span className="bg-pastel-lilac text-lilac-ink rounded-full px-2 py-0.5 text-[10px] font-bold tracking-wide uppercase">
            {t('common.recommended')}
          </span>
        )}
      </span>
      <span className="text-xs text-body">
        {counted ? t(counted[0], counted[1]) : t(unavailable ?? `export.formats.${format}.hint`)}
      </span>
    </button>
  )
}
