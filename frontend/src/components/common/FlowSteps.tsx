import { Check } from 'lucide-react'
import { useTranslation } from 'react-i18next'

const STEPS = ['upload', 'check', 'export'] as const
export type FlowStep = (typeof STEPS)[number]

/**
 * Where the reader is in the three steps (Upload → Check → Export). Finished steps get a sage
 * tick, the current step the brand amber, the next steps stay quiet. Text, not only colour, says
 * which is current (aria-current and the visible number/tick). "finished" (after a download):
 * every step is done.
 */
export function FlowSteps({ current }: { current: FlowStep | 'finished' }) {
  const { t } = useTranslation()
  const at = current === 'finished' ? STEPS.length : STEPS.indexOf(current)
  return (
    <ol
      aria-label={t('flow.label')}
      className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs font-bold"
    >
      {STEPS.map((step, index) => {
        const done = index < at
        const active = index === at
        return (
          <li key={step} className="flex items-center gap-2">
            <span
              aria-current={active ? 'step' : undefined}
              className={`inline-flex items-center gap-1.5 rounded-full py-1 pr-3 pl-1 ${
                active
                  ? 'bg-amber-light text-brown-deep ring-amber/60 ring-1'
                  : done
                    ? 'text-sage-ink'
                    : 'text-muted'
              }`}
            >
              <span
                className={`flex size-5 items-center justify-center rounded-full text-[11px] ${
                  active
                    ? 'bg-amber text-on-amber'
                    : done
                      ? 'bg-pastel-sage text-sage-ink ring-sage-mid/70 ring-1'
                      : 'bg-surface ring-line ring-1'
                }`}
              >
                {done ? <Check className="size-3" aria-hidden /> : index + 1}
              </span>
              {t(`flow.${step}`)}
              {done && <span className="sr-only">{t('flow.done')}</span>}
            </span>
            {index < STEPS.length - 1 && (
              <span aria-hidden className={`h-px w-6 ${done ? 'bg-sage-mid' : 'bg-line'}`} />
            )}
          </li>
        )
      })}
    </ol>
  )
}
