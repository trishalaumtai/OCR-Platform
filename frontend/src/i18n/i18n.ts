/**
 * Interface language: English (default) and Bahasa Melayu.
 *
 * Only platform text is translated. OCR results are never passed through here: document text is
 * shown exactly as the OCR service returned it (or as the reviewer corrected it).
 *
 * The chosen language is the only thing this module stores in the browser (localStorage key
 * below). English is used on first visit; the browser's own language is deliberately not used.
 */
import i18n, { type TFunction } from 'i18next'
import { initReactI18next } from 'react-i18next'
import en from './locales/en.json'
import ms from './locales/ms.json'

export const SUPPORTED_LANGUAGES = ['en', 'ms'] as const
export type Language = (typeof SUPPORTED_LANGUAGES)[number]
export const DEFAULT_LANGUAGE: Language = 'en'
export const LANGUAGE_STORAGE_KEY = 'ocr-platform.language'

export function isLanguage(value: unknown): value is Language {
  return SUPPORTED_LANGUAGES.includes(value as Language)
}

/** The saved choice, or English. Never throws (storage can be blocked). */
export function readStoredLanguage(
  storage: Pick<Storage, 'getItem'> | undefined = safeStorage(),
): Language {
  try {
    const value = storage?.getItem(LANGUAGE_STORAGE_KEY)
    return isLanguage(value) ? value : DEFAULT_LANGUAGE
  } catch {
    return DEFAULT_LANGUAGE
  }
}

export function storeLanguage(
  language: Language,
  storage: Pick<Storage, 'setItem'> | undefined = safeStorage(),
): void {
  try {
    storage?.setItem(LANGUAGE_STORAGE_KEY, language)
  } catch {
    // Storage blocked (private mode): the choice simply lasts for this visit.
  }
}

function safeStorage(): Storage | undefined {
  try {
    return typeof window === 'undefined' ? undefined : window.localStorage
  } catch {
    return undefined
  }
}

void i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, ms: { translation: ms } },
  lng: readStoredLanguage(),
  fallbackLng: DEFAULT_LANGUAGE,
  supportedLngs: [...SUPPORTED_LANGUAGES],
  // React already escapes text, so i18next must not escape it a second time.
  interpolation: { escapeValue: false },
})

function applyLanguage(language: string) {
  if (typeof document !== 'undefined') document.documentElement.lang = language
}
applyLanguage(i18n.language)
i18n.on('languageChanged', (language) => {
  applyLanguage(language)
  if (isLanguage(language)) storeLanguage(language)
})

export function currentLanguage(): Language {
  return isLanguage(i18n.resolvedLanguage) ? i18n.resolvedLanguage : DEFAULT_LANGUAGE
}

/** A translatable message produced outside React (validation, warnings), rendered with `t`. */
export interface Message {
  key: string
  values?: Record<string, string | number>
}

export function translate(t: TFunction, message: Message): string {
  return t(message.key, message.values ?? {})
}

/**
 * Text that arrives from the backend in English (goal labels, the mock notice, error messages).
 * In English the backend's own wording is shown unchanged, so the two can never drift apart.
 * In another language the frontend's translation for that id or error code is shown, falling back
 * to the backend's English text if there is none.
 */
export function backendText(t: TFunction, language: string, key: string, english: string): string {
  if (language === DEFAULT_LANGUAGE) return english
  return t(`backend.${key}`, { defaultValue: english })
}

/** A user-facing error with a stable code, e.g. a ProcessingError or an ApiError. */
export function errorText(
  t: TFunction,
  language: string,
  error: { code: string; message: string; simulated?: boolean },
): string {
  const key = error.simulated ? `errors.${error.code}_simulated` : `errors.${error.code}`
  return backendText(t, language, key, error.message)
}

/** A goal's name in the current language (the backend's own label in English). */
export function goalLabel(
  t: TFunction,
  language: string,
  goal: { id: string; label: string },
): string {
  return backendText(t, language, `goals.${goal.id}.label`, goal.label)
}

export default i18n
