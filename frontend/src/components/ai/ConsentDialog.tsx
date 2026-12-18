import { LoaderCircle, Send } from 'lucide-react'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { AssistantStatus } from '../../types/assistant'
import { sentScope, type ConsentFlow } from '../../utils/aiTools'
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from '../common/buttonStyles'
import { Dialog } from '../common/Dialog'

interface ConsentDialogProps {
  flow: ConsentFlow
  status: AssistantStatus | 'checking' | 'error'
  pageCount: number
  sending: boolean
  onAgree: (agreed: boolean) => void
  onRemember: (remember: boolean) => void
  onCancel: () => void
  onConfirm: () => void
}

/**
 * "Send this document's text to the AI?" What is sent (all pages, some pages, or only the most
 * relevant ones), where it goes, and that nothing changes unless a suggestion is accepted. The
 * box is never ticked in advance, and "Send and run" stays disabled until it is. A second box,
 * also unticked, stops the dialog from asking again in this browser (Privacy turns it back on).
 */
export function ConsentDialog({
  flow,
  status,
  pageCount,
  sending,
  onAgree,
  onRemember,
  onCancel,
  onConfirm,
}: ConsentDialogProps) {
  const { t } = useTranslation()
  const checkboxId = useId()
  const rememberId = useId()
  const checkboxRef = useRef<HTMLInputElement>(null)
  if (flow.phase !== 'asking') return null

  const scope = sentScope(flow.draft, pageCount)
  const what =
    scope.kind === 'compare'
      ? t('aiTools.consent.sendCompare')
      : scope.kind === 'relevant'
        ? t('aiTools.consent.sendRelevant')
        : scope.kind === 'pages'
          ? t('aiTools.consent.sendPages', {
              count: scope.pages.length,
              pages: scope.pages.map((p) => p + 1).join(', '),
            })
          : t('aiTools.consent.sendAll', { count: scope.pages })
  const location = typeof status === 'object' ? status.model_location : null

  return (
    <Dialog
      title={t('aiTools.consent.title', { tool: t(`aiTools.tools.${flow.draft.tool}.name`) })}
      onClose={onCancel}
      initialFocus={checkboxRef}
      footer={
        <>
          <button type="button" onClick={onCancel} className={SECONDARY_BUTTON}>
            {t('common.cancel')}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={!flow.agreed || sending}
            aria-busy={sending}
            className={`${PRIMARY_BUTTON} py-1.5`}
            data-testid="consent-confirm"
          >
            {sending ? (
              <LoaderCircle className="size-4 animate-spin" aria-hidden />
            ) : (
              <Send className="size-4" aria-hidden />
            )}
            {t('aiTools.consent.confirm')}
          </button>
        </>
      }
    >
      <ul className="text-body list-disc space-y-1.5 pl-5">
        <li>
          <span className="font-semibold">{t('aiTools.consent.whatLabel')}</span> {what}{' '}
          {t('aiTools.consent.fileNever')}
        </li>
        <li>
          <span className="font-semibold">{t('aiTools.consent.whereLabel')}</span>{' '}
          {location ? t(`assistant.consent.where.${location}`) : t('aiTools.consent.whereUnknown')}{' '}
          {t('aiTools.consent.noOutside')}
        </li>
        <li>{t('aiTools.consent.noChanges')}</li>
        <li>{t('aiTools.consent.mayBeWrong')}</li>
      </ul>
      <label
        htmlFor={checkboxId}
        className="rounded-panel border-line bg-cream text-ink flex items-start gap-2 border px-3.5 py-3"
      >
        <input
          ref={checkboxRef}
          id={checkboxId}
          type="checkbox"
          checked={flow.agreed}
          onChange={(event) => onAgree(event.target.checked)}
          className="accent-amber mt-0.5 size-4 shrink-0"
          data-testid="consent-checkbox"
        />
        <span className="font-semibold">{t('aiTools.consent.agree')}</span>
      </label>
      <label htmlFor={rememberId} className="text-body flex items-start gap-2 px-3.5 text-sm">
        <input
          id={rememberId}
          type="checkbox"
          checked={flow.remember}
          disabled={!flow.agreed}
          onChange={(event) => onRemember(event.target.checked)}
          className="accent-amber mt-0.5 size-4 shrink-0 disabled:opacity-50"
          data-testid="consent-remember"
        />
        <span>{t('aiTools.consent.remember')}</span>
      </label>
    </Dialog>
  )
}
