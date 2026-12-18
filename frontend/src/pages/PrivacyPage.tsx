import {
  ArrowLeft,
  Bot,
  Clock3,
  Info,
  Lock,
  ScanText,
  ScrollText,
  Server,
  Target,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { SECONDARY_BUTTON } from '../components/common/buttonStyles'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { setAiConsentRemembered, useAiConsentRemembered } from '../hooks/useAiConsentMemory'
import { useOcrCapabilities } from '../hooks/useOcrCapabilities'
import { getAssistantStatus } from '../services/api'
import type { AssistantStatus } from '../types/assistant'

/** Each privacy promise gets its own pastel tile and icon, so the notice is scannable. */
const SECTION_STYLE: Record<string, { icon: LucideIcon; tone: string }> = {
  what: { icon: Info, tone: 'bg-pastel-sky text-sky-ink ring-sky-mid/50' },
  why: { icon: Target, tone: 'bg-pastel-lilac text-lilac-ink ring-lilac-mid/50' },
  ocr: { icon: ScanText, tone: 'bg-pastel-peach text-peach-ink ring-peach-mid/50' },
  keep: { icon: Clock3, tone: 'bg-pastel-butter text-butter-ink ring-butter-mid/60' },
  service: { icon: Server, tone: 'bg-pastel-mint text-mint-ink ring-mint-mid/50' },
  assistant: { icon: Bot, tone: 'bg-pastel-rose text-rose-ink ring-rose-mid/50' },
  logs: { icon: ScrollText, tone: 'bg-pastel-sand text-sand-ink ring-sand-mid/50' },
  https: { icon: Lock, tone: 'bg-pastel-sage text-sage-ink ring-sage-mid/50' },
}

/**
 * Plain-language privacy notice for the prototype. Wording that depends on the configuration
 * (retention period, where the assistant's model runs) comes from the
 * backend, so the page describes what this installation actually does.
 */
export function PrivacyPage() {
  const { t } = useTranslation()
  const { capabilities } = useOcrCapabilities()
  const [assistant, setAssistant] = useState<AssistantStatus | null>(null)
  const aiConsentRemembered = useAiConsentRemembered()

  useEffect(() => {
    const controller = new AbortController()
    getAssistantStatus(controller.signal).then(setAssistant, () => setAssistant(null))
    return () => controller.abort()
  }, [])

  // Wait for the configuration: never describe a set-up this platform may not have.
  const hours = capabilities?.retention_hours
  const sections: { key: string; body: string }[] = [
    { key: 'what', body: t('privacy.what.body') },
    { key: 'why', body: t('privacy.why.body') },
    { key: 'ocr', body: t('privacy.ocr.body') },
    { key: 'keep', body: hours ? t('privacy.keep.body', { hours }) : '' },
    { key: 'service', body: t('privacy.service.body') },
    {
      key: 'assistant',
      body:
        assistant && !assistant.enabled
          ? t('privacy.assistantOff')
          : [
              t('privacy.assistant.body'),
              assistant ? t(`assistant.consent.where.${assistant.model_location}`) : '',
            ]
              .filter(Boolean)
              .join(' '),
    },
    { key: 'logs', body: t('privacy.logs.body') },
    { key: 'https', body: t('privacy.https.body') },
  ]

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-4 sm:p-6 lg:p-8">
      <PageHeader title={t('privacy.title')} description={t('privacy.description')} />
      <Panel className="overflow-hidden">
        <div aria-hidden className="bg-amber h-[3px]" />
        <div className="divide-line-soft divide-y">
          {sections
            .filter(({ body }) => body)
            .map(({ key, body }) => {
              const style = SECTION_STYLE[key]
              const Icon = style?.icon ?? Info
              return (
                <section
                  key={key}
                  className="flex items-start gap-3.5 px-5 py-4"
                  aria-labelledby={`privacy-${key}`}
                >
                  <span
                    className={`mt-0.5 flex size-10 shrink-0 items-center justify-center rounded-[14px] ring-1 ${style?.tone ?? 'bg-cream text-bronze ring-line'}`}
                    aria-hidden
                  >
                    <Icon className="size-5" />
                  </span>
                  <div className="min-w-0">
                    <h2 id={`privacy-${key}`} className="text-ink text-lg font-bold">
                      {t(`privacy.${key}.title`)}
                    </h2>
                    <p className="text-body mt-1.5 text-sm leading-relaxed">{body}</p>
                  </div>
                </section>
              )
            })}
        </div>
      </Panel>
      {/* "Don't ask me again" for the AI tools: shown, and undone, here. */}
      {assistant?.enabled !== false && (
        <Panel className="overflow-hidden">
          <section
            className="flex flex-wrap items-start gap-3.5 px-5 py-4"
            aria-labelledby="privacy-aiConsent"
            data-testid="privacy-ai-consent"
          >
            <span
              className="bg-amber-light text-brown-deep ring-amber/50 mt-0.5 flex size-10 shrink-0 items-center justify-center rounded-[14px] ring-1"
              aria-hidden
            >
              <Bot className="size-5" />
            </span>
            <div className="min-w-0 flex-1 basis-64">
              <h2 id="privacy-aiConsent" className="text-ink text-lg font-bold">
                {t('privacy.aiConsent.title')}
              </h2>
              <p className="text-body mt-1.5 text-sm leading-relaxed">
                {aiConsentRemembered
                  ? t('privacy.aiConsent.remembered')
                  : t('privacy.aiConsent.asking')}
              </p>
            </div>
            {aiConsentRemembered && (
              <button
                type="button"
                className={SECONDARY_BUTTON}
                onClick={() => setAiConsentRemembered(false)}
              >
                {t('privacy.aiConsent.askAgain')}
              </button>
            )}
          </section>
        </Panel>
      )}
      <p className="text-body text-sm">{t('privacy.contact')}</p>
      <Link to="/upload" className={SECONDARY_BUTTON}>
        <ArrowLeft className="size-4" aria-hidden /> {t('privacy.back')}
      </Link>
    </div>
  )
}
