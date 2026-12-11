import { X } from 'lucide-react'
import { useEffect, useId, useRef, type ReactNode, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'

interface DialogProps {
  title: string
  /** Called on Escape, the close button and Cancel buttons inside. */
  onClose: () => void
  children: ReactNode
  /** Buttons along the bottom. */
  footer?: ReactNode
  /** The element to focus first (else the dialog's first focusable control). */
  initialFocus?: RefObject<HTMLElement | null>
}

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/**
 * A modal dialog: the native `<dialog>` opened with showModal(), so the rest of the page is inert
 * and screen readers announce it by its title. Tab and Shift+Tab stay inside it, Escape closes it,
 * and focus goes back to where it was when it closes. Render it only while it is open.
 */
export function Dialog({ title, onClose, children, footer, initialFocus }: DialogProps) {
  const { t } = useTranslation()
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const onCloseRef = useRef(onClose)
  const initialFocusRef = useRef(initialFocus)
  useEffect(() => {
    onCloseRef.current = onClose
    initialFocusRef.current = initialFocus
  })

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    if (!dialog.open) {
      if (typeof dialog.showModal === 'function') dialog.showModal()
      else dialog.setAttribute('open', '')
    }
    const first = initialFocusRef.current?.current ?? dialog.querySelector<HTMLElement>(FOCUSABLE)
    first?.focus()
    return () => {
      if (dialog.open) dialog.close()
      // Back to the button that opened it (if it is still on the page).
      if (previous?.isConnected) window.setTimeout(() => previous.focus(), 0)
    }
    // Opened once per mount; the focus target is read at that moment.
  }, [])

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      aria-modal="true"
      onCancel={(event) => {
        // Escape: close through React state, not the browser alone.
        event.preventDefault()
        onCloseRef.current()
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Tab' || !ref.current) return
        const items = [...ref.current.querySelectorAll<HTMLElement>(FOCUSABLE)]
        if (items.length === 0) return
        const first = items[0]
        const last = items[items.length - 1]
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault()
          last.focus()
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault()
          first.focus()
        }
      }}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-2xl border border-stone-200 bg-white p-0 text-stone-800 shadow-2xl backdrop:bg-stone-900/40"
    >
      <div className="flex items-start gap-3 border-b border-stone-100 px-5 py-3">
        <h2 id={titleId} className="min-w-0 flex-1 text-[15px] font-bold tracking-tight">
          {title}
        </h2>
        <button
          type="button"
          onClick={onClose}
          aria-label={t('common.close')}
          title={t('common.close')}
          className="rounded-full p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-800 focus-visible:outline-2 focus-visible:outline-stone-500"
        >
          <X className="size-4" />
        </button>
      </div>
      <div className="space-y-3 px-5 py-4 text-sm">{children}</div>
      {footer && (
        <div className="flex flex-wrap justify-end gap-2 border-t border-stone-100 px-5 py-3">
          {footer}
        </div>
      )}
    </dialog>
  )
}
