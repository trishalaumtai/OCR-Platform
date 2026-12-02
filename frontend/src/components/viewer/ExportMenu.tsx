import { Check, ChevronDown, Download } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExportFormat, ProcessDocumentResponse } from '../../types/ocr'
import { applyEdits, type ElementEdits } from '../../utils/edits'
import {
  buildExport,
  csvTables,
  downloadFile,
  toPlainText,
  type SupportedExport,
} from '../../utils/exportResult'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

const ORDER: SupportedExport[] = ['txt', 'md', 'csv', 'json']

interface ExportMenuProps {
  response: ProcessDocumentResponse
  edits: ElementEdits
  /** The goal's preferred formats; the first one this platform supports is marked "Recommended". */
  goalFormats: ExportFormat[]
}

/**
 * "Export" button with a small menu of formats. Files are built in the browser from the reviewed
 * result (OCR output plus the reviewer's corrections); nothing is sent to the backend.
 */
export function ExportMenu({ response, edits, goalFormats }: ExportMenuProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [lastFile, setLastFile] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const editCount = Object.keys(edits).length

  const availability = useMemo(() => {
    const reviewed = applyEdits(response.result, edits)
    const hasText = toPlainText(reviewed) !== ''
    const tableCount = csvTables(reviewed).length
    return {
      // Translation keys explaining why a format is greyed out.
      txt: hasText ? null : 'export.noText',
      md: hasText ? null : 'export.noText',
      csv: tableCount > 0 ? null : 'export.noTables',
      json: null,
    } satisfies Record<SupportedExport, string | null>
  }, [response, edits])

  const recommended = goalFormats.find(
    (f): f is SupportedExport =>
      (ORDER as string[]).includes(f) && availability[f as SupportedExport] === null,
  )

  // Close on a click outside or Escape, like any menu.
  useEffect(() => {
    if (!open) return
    const onPointer = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  // The "Downloaded" confirmation fades after a few seconds.
  useEffect(() => {
    if (!lastFile) return
    const timer = window.setTimeout(() => setLastFile(null), 4000)
    return () => window.clearTimeout(timer)
  }, [lastFile])

  function exportAs(format: SupportedExport) {
    const file = buildExport(format, response, edits)
    downloadFile(file.filename, file.content, file.mime)
    setLastFile(file.filename)
    setOpen(false)
  }

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        className={SECONDARY_BUTTON}
      >
        <Download className="size-4" aria-hidden /> {t('export.button')}
        <ChevronDown className="size-3.5" aria-hidden />
      </button>
      <span role="status" className="sr-only">
        {lastFile ? t('export.downloaded', { file: lastFile }) : ''}
      </span>
      {lastFile && !open && (
        <p className="absolute top-full right-0 z-20 mt-1.5 flex items-center gap-1 rounded-full bg-emerald-50 px-3 py-1 text-xs whitespace-nowrap text-emerald-800 shadow-sm max-sm:fixed max-sm:inset-x-4 max-sm:top-auto max-sm:bottom-4 max-sm:justify-center max-sm:whitespace-normal">
          <Check className="size-3.5" aria-hidden /> {t('export.downloaded', { file: lastFile })}
        </p>
      )}
      {open && (
        <div
          role="menu"
          aria-label={t('export.menuLabel')}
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
                disabled={unavailable !== null}
                onClick={() => exportAs(format)}
                className="hover:bg-brand-50 focus-visible:bg-brand-50 flex w-full flex-col items-start px-4 py-2 text-left outline-none disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent"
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
          <p className="border-t border-stone-100 px-4 pt-2 pb-1 text-[11px] text-stone-400">
            {t('export.planned')}
          </p>
        </div>
      )}
    </div>
  )
}
