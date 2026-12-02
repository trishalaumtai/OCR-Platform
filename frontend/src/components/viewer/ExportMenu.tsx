import { Check, ChevronDown, CircleAlert, Download, LoaderCircle } from 'lucide-react'
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react'
import { useTranslation } from 'react-i18next'
import type { ExportFormat, ProcessDocumentResponse } from '../../types/ocr'
import { applyEdits, type ElementEdits } from '../../utils/edits'
import {
  buildExport,
  csvTables,
  downloadBlob,
  downloadFile,
  exportFilename,
  MIME,
  searchablePdfSupported,
  toPlainText,
  type SupportedExport,
} from '../../utils/exportResult'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

const ORDER: SupportedExport[] = ['docx', 'pdf', 'txt', 'md', 'csv', 'json']

interface ExportMenuProps {
  response: ProcessDocumentResponse
  edits: ElementEdits
  /** The uploaded file (needed for the searchable PDF, which keeps the original pages). */
  file: File | null
  /** The goal's preferred formats; the first one this platform supports is marked "Recommended". */
  goalFormats: ExportFormat[]
}

/**
 * "Export" button with a small menu of formats. Files are built in the browser from the reviewed
 * result (OCR output plus the reviewer's corrections); nothing is sent to the backend. Word and the
 * searchable PDF load their libraries only when chosen, and Word fetches picture crops through
 * the platform's media proxy.
 */
export function ExportMenu({ response, edits, file, goalFormats }: ExportMenuProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [lastFile, setLastFile] = useState<string | null>(null)
  const [busy, setBusy] = useState<SupportedExport | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const editCount = Object.keys(edits).length

  const availability = useMemo(() => {
    const reviewed = applyEdits(response.result, edits)
    const hasText = toPlainText(reviewed) !== ''
    const tableCount = csvTables(reviewed).length
    return {
      // Translation keys explaining why a format is greyed out.
      docx: hasText || reviewed.pages.some((p) => p.elements.length) ? null : 'export.noText',
      pdf: !file
        ? 'export.noOriginal'
        : searchablePdfSupported(file)
          ? null
          : 'export.noPdfForFormat',
      txt: hasText ? null : 'export.noText',
      md: hasText ? null : 'export.noText',
      csv: tableCount > 0 ? null : 'export.noTables',
      json: null,
    } satisfies Record<SupportedExport, string | null>
  }, [response, edits, file])

  const recommended = goalFormats.find(
    (f) => (ORDER as string[]).includes(f) && availability[f as SupportedExport] === null,
  ) as SupportedExport | undefined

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
    return [...(menuRef.current?.querySelectorAll<HTMLButtonElement>('[role=menuitem]') ?? [])]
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

  async function exportAs(format: SupportedExport) {
    if (availability[format] !== null || busy) return
    setOpen(false)
    setFailure(null)
    triggerRef.current?.focus()
    if (format !== 'docx' && format !== 'pdf') {
      const built = buildExport(format, response, edits)
      downloadFile(built.filename, built.content, built.mime)
      setLastFile(built.filename)
      return
    }
    const filename = exportFilename(response.uploaded_file.filename, format, response.simulated)
    const reviewed = applyEdits(response.result, edits)
    setBusy(format)
    try {
      if (format === 'docx') {
        const { buildDocx } = await import('../../utils/docxExport')
        const blob = await buildDocx(reviewed, {
          title: response.uploaded_file.filename,
          simulated: response.simulated,
          labels: {
            simulatedNote: t('export.docxSimulatedNote'),
            imageDescription: t('elements.description'),
            textInImage: t('elements.textInImage'),
            imageMissing: t('export.imageMissing'),
          },
        })
        downloadBlob(filename, blob)
      } else {
        const { buildSearchablePdf } = await import('../../utils/searchablePdf')
        const pdf = await buildSearchablePdf(file!, reviewed, {
          simulated: response.simulated,
          simulatedNote: t('export.pdfSimulatedNote'),
        })
        downloadBlob(filename, new Blob([pdf.bytes as BlobPart], { type: MIME.pdf }))
      }
      setLastFile(filename)
    } catch (error) {
      const code = (error as { code?: string }).code
      setFailure(code === 'encrypted' ? 'export.failedEncrypted' : 'export.failed')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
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
          className="absolute top-full right-0 z-20 mt-1.5 flex w-72 items-start gap-1.5 rounded-2xl bg-red-50 px-3 py-2 text-xs text-red-800 shadow-sm max-sm:fixed max-sm:inset-x-4 max-sm:top-auto max-sm:bottom-4 max-sm:w-auto"
        >
          <CircleAlert className="mt-px size-3.5 shrink-0" aria-hidden /> {t(failure)}
        </p>
      )}
      {lastFile && !open && (
        <p className="absolute top-full right-0 z-20 mt-1.5 flex items-center gap-1 rounded-full bg-emerald-50 px-3 py-1 text-xs whitespace-nowrap text-emerald-800 shadow-sm max-sm:fixed max-sm:inset-x-4 max-sm:top-auto max-sm:bottom-4 max-sm:justify-center max-sm:whitespace-normal">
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
          className="absolute top-full right-0 z-20 mt-1.5 w-72 overflow-hidden rounded-2xl border border-stone-200 bg-white py-1.5 shadow-xl max-sm:fixed max-sm:inset-x-3 max-sm:top-auto max-sm:bottom-3 max-sm:w-auto"
        >
          <p className="px-4 pt-1 pb-2 text-xs text-stone-500">
            {editCount > 0 ? t('export.includes', { count: editCount }) : t('export.asShown')}
            {response.simulated && ` ${t('export.simulatedNote')}`}
          </p>
          {ORDER.map((format) => {
            const unavailable = availability[format]
            return (
              <button
                key={format}
                type="button"
                role="menuitem"
                tabIndex={-1}
                // Unavailable formats stay focusable so screen readers can say why (ARIA menu pattern).
                aria-disabled={unavailable !== null}
                onClick={() => void exportAs(format)}
                className="hover:bg-brand-50 focus-visible:bg-brand-50 flex w-full flex-col items-start px-4 py-2 text-left outline-none aria-disabled:cursor-not-allowed aria-disabled:opacity-50 aria-disabled:hover:bg-transparent"
              >
                <span className="flex items-center gap-2 text-sm font-semibold text-stone-800">
                  {t(`export.formats.${format}.label`)}
                  {format === recommended && (
                    <span className="bg-brand-100 text-brand-900 rounded-full px-1.5 py-0.5 text-[10px] font-bold tracking-wide uppercase">
                      {t('common.recommended')}
                    </span>
                  )}
                </span>
                <span className="text-xs text-stone-500">
                  {t(unavailable ?? `export.formats.${format}.hint`)}
                </span>
              </button>
            )
          })}
          <p className="border-t border-stone-100 px-4 pt-2 pb-1 text-[11px] text-stone-500">
            {t('export.planned')}
          </p>
        </div>
      )}
    </div>
  )
}
