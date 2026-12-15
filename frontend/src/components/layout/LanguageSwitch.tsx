import { useTranslation } from 'react-i18next'
import { setLanguage, SUPPORTED_LANGUAGES, type Language } from '../../i18n/i18n'

/** Each language gets its own pastel when selected. */
const LANGUAGE_TONES: Record<Language, string> = {
  en: 'bg-pastel-peach text-peach-ink',
  ms: 'bg-pastel-sky text-sky-ink',
}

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
      className="flex items-center rounded-full border border-sand-mid/50 bg-cream/60 p-0.5 text-xs font-bold shadow-soft-sm"
    >
      {SUPPORTED_LANGUAGES.map((language) => {
        const selected = language === current
        return (
          <button
            key={language}
            type="button"
            lang={language}
            onClick={() => void setLanguage(language)}
            aria-pressed={selected}
            title={t(`language.${language}`)}
            className={`rounded-full px-2.5 py-1 transition focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-bronze ${
              selected
                ? `${LANGUAGE_TONES[language]} shadow-soft-sm`
                : 'text-muted hover:bg-surface hover:text-ink'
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
