import { useTranslation } from 'react-i18next'
import { setLanguage, SUPPORTED_LANGUAGES, type Language } from '../../i18n/i18n'

/** The selected language uses the AKAL amber accent; ink-on-amber is AA (6.4:1). */
const SELECTED_LANGUAGE = 'bg-amber text-on-amber ring-1 ring-gold/60 shadow-soft-sm'

/**
 * EN | BM switch in the header. Changes the interface language instantly (no reload) and
 * remembers the choice in this browser. It never changes OCR results.
 */
export function LanguageSwitch() {
  const { t, i18n } = useTranslation()
  const current = i18n.resolvedLanguage as Language

  return (
    <div
      role="group"
      aria-label={t('language.label')}
      className="border-line bg-cream shadow-soft-sm flex items-center rounded-full border p-0.5 text-xs font-bold"
    >
      {SUPPORTED_LANGUAGES.map((language) => {
        const selected = language === current
        return (
          <button
            key={language}
            type="button"
            lang={language}
            // If the dictionary cannot be downloaded (the site was updated), the new-version banner says
            // so; the interface stays as it is.
            onClick={() => void setLanguage(language).catch(() => undefined)}
            aria-pressed={selected}
            title={t(`language.${language}`)}
            className={`focus-visible:outline-bronze-strong rounded-full px-2.5 py-1 transition focus-visible:outline-2 focus-visible:outline-offset-1 ${
              selected ? SELECTED_LANGUAGE : 'text-body hover:bg-surface hover:text-ink'
            }`}
          >
            {/* Spoken as "EN (English)": the visible text is part of the name (voice control). */}
            {t(`language.short.${language}`)}
            <span className="sr-only"> ({t(`language.${language}`)})</span>
          </button>
        )
      })}
    </div>
  )
}
