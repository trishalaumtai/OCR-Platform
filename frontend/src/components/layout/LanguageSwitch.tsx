import { useTranslation } from 'react-i18next'
import { SUPPORTED_LANGUAGES, type Language } from '../../i18n/i18n'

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
      className="flex items-center rounded-full border border-stone-200 bg-white p-0.5 text-xs font-bold"
    >
      {SUPPORTED_LANGUAGES.map((language) => {
        const selected = language === current
        return (
          <button
            key={language}
            type="button"
            lang={language}
            onClick={() => void i18n.changeLanguage(language)}
            aria-pressed={selected}
            aria-label={t(`language.${language}`)}
            title={t(`language.${language}`)}
            className={`focus-visible:outline-brand-500 rounded-full px-2.5 py-1 transition focus-visible:outline-2 focus-visible:outline-offset-1 ${
              selected
                ? 'from-brand-300 to-brand-500 text-brand-950 bg-linear-to-r shadow-sm'
                : 'text-stone-500 hover:bg-stone-100 hover:text-stone-800'
            }`}
          >
            {t(`language.short.${language}`)}
          </button>
        )
      })}
    </div>
  )
}
