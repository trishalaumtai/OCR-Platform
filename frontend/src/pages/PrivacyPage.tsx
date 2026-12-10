import { ArrowLeft } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { SECONDARY_BUTTON } from '../components/common/buttonStyles'
import { PageHeader } from '../components/common/PageHeader'
import { Panel } from '../components/common/Panel'
import { useOcrCapabilities } from '../hooks/useOcrCapabilities'
import { getAssistantStatus } from '../services/api'
import type { AssistantStatus } from '../types/assistant'

/**
 * Plain-language privacy notice for the prototype. Wording that depends on the configuration
 * (retention period, simulated or real OCR, where the assistant's model runs) comes from the
 * backend, so the page describes what this installation actually does.
 */
export function PrivacyPage() {
  const { t } = useTranslation()
  const { capabilities } = useOcrCapabilities()
  const [assistant, setAssistant] = useState<AssistantStatus | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getAssistantStatus(controller.signal).then(setAssistant, () => setAssistant(null))
    return () => controller.abort()
  }, [])

  // Wait for the configuration: never describe a set-up (e.g. simulated OCR) this platform may not have.
  const hours = capabilities?.retention_hours
  const sections: { key: string; body: string }[] = [
    { key: 'what', body: t('privacy.what.body') },
    { key: 'why', body: t('privacy.why.body') },
    {
      key: 'ocr',
      body: !capabilities
        ? ''
        : capabilities.ocr_mode === 'live'
          ? t('privacy.ocr.live')
          : t('privacy.ocr.mock'),
    },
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
    <div className="mx-auto max-w-3xl space-y-5 p-4 sm:p-6">
      <PageHeader title={t('privacy.title')} description={t('privacy.description')} />
      <Panel>
        <div className="divide-y divide-stone-100">
          {sections
            .filter(({ body }) => body)
            .map(({ key, body }) => (
              <section key={key} className="px-5 py-4" aria-labelledby={`privacy-${key}`}>
                <h2 id={`privacy-${key}`} className="text-[15px] font-bold text-stone-800">
                  {t(`privacy.${key}.title`)}
                </h2>
                <p className="mt-1 text-sm leading-relaxed text-stone-700">{body}</p>
              </section>
            ))}
        </div>
      </Panel>
      <p className="text-sm text-stone-600">{t('privacy.contact')}</p>
      <Link to="/upload" className={SECONDARY_BUTTON}>
        <ArrowLeft className="size-4" aria-hidden /> {t('privacy.back')}
      </Link>
    </div>
  )
}
