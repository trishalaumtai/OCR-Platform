/**
 * Interface language: English (default) and Bahasa Melayu.
 *
 * Only platform text is translated. OCR results are never passed through here: document text is
 * shown exactly as the OCR service returned it (or as the reviewer corrected it).
 *
 * The chosen language is the only thing this module stores in the browser (localStorage key
 * below). English is used on first visit; the browser's own language is deliberately not used.
 *
 * English is bundled; other dictionaries are loaded on demand (`setLanguage`), so English users
 * never download them. `i18nReady` resolves once the saved language is loaded; main.tsx waits for
 * it before the first render, so a Bahasa Melayu user never sees an English flash.
 */
import i18n, { type TFunction } from 'i18next'
import { initReactI18next } from 'react-i18next'
import type { ErrorDetails } from '../types/ocr'
import { formatTime } from '../utils/format'
import en from './locales/en.json'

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

/** Dictionaries other than English, each in its own small file loaded when first needed. */
const LOADERS: Record<Exclude<Language, 'en'>, () => Promise<{ default: object }>> = {
  ms: () => import('./locales/ms.json'),
}

/** Makes sure a language's dictionary is available (downloads it the first time). */
export async function loadLanguage(language: Language): Promise<void> {
  if (language === DEFAULT_LANGUAGE || i18n.hasResourceBundle(language, 'translation')) return
  const dictionary = await LOADERS[language as Exclude<Language, 'en'>]()
  i18n.addResourceBundle(language, 'translation', dictionary.default)
}

/** Switch the interface language (loading its dictionary first). The choice is remembered. */
export async function setLanguage(language: Language): Promise<void> {
  await loadLanguage(language)
  await i18n.changeLanguage(language)
}

function applyLanguage(language: string) {
  if (typeof document === 'undefined') return
  document.documentElement.lang = language
  // The browser tab shows the name in the interface language too (finding R2.5).
  document.title = `${i18n.t('shell.brand.first')} ${i18n.t('shell.brand.second')}`
}

const savedLanguage = readStoredLanguage()

export const i18nReady: Promise<void> = (async () => {
  await i18n.use(initReactI18next).init({
    resources: { en: { translation: en } },
    lng: DEFAULT_LANGUAGE,
    fallbackLng: DEFAULT_LANGUAGE,
    supportedLngs: [...SUPPORTED_LANGUAGES],
    // React already escapes text, so i18next must not escape it a second time.
    interpolation: { escapeValue: false },
  })
  applyLanguage(i18n.language)
  // Registered after the initial English set-up, so that step never overwrites the saved choice.
  i18n.on('languageChanged', (language) => {
    applyLanguage(language)
    if (isLanguage(language)) storeLanguage(language)
  })
  if (savedLanguage !== DEFAULT_LANGUAGE) {
    // If the dictionary cannot be downloaded, the interface simply stays in English.
    await setLanguage(savedLanguage).catch(() => undefined)
  }
})()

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
 * Text that arrives from the backend in English (goal labels, error messages).
 * In English the backend's own wording is shown unchanged, so the two can never drift apart.
 * In another language the frontend's translation for that id or error code is shown, falling back
 * to the backend's English text if there is none.
 */
export function backendText(t: TFunction, language: string, key: string, english: string): string {
  if (language === DEFAULT_LANGUAGE) return english
  return t(`backend.${key}`, { defaultValue: english })
}

/** Error codes whose message the frontend writes itself (in both languages), from `details`. */
const LIMIT_CODES = new Set([
  'daily_page_quota_exceeded',
  'active_job_limit_exceeded',
  'user_rate_limited',
  'ip_rate_limited',
  'service_busy',
  'login_rate_limited',
  'assistant_rate_limited',
  'too_many_uploads',
  'queue_full',
  'too_many_pages',
  'image_too_large',
  'batch_limit_exceeded',
])

/** A user-facing error with a stable code, e.g. a ProcessingError or an ApiError. */
export function errorText(
  t: TFunction,
  language: string,
  error: { code: string; message: string; details?: ErrorDetails },
): string {
  // Limits: worded by the frontend with the numbers from the backend, the reset time in local time.
  if (LIMIT_CODES.has(error.code) && error.details) {
    const d = error.details
    // One message per batch limit (number of documents, total size, total pages).
    const key =
      error.code === 'batch_limit_exceeded'
        ? `limits.${d.kind ?? 'batch_files'}`
        : `limits.${error.code}`
    if (error.code === 'image_too_large' && d.megapixels == null) {
      return t('limits.image_too_large_unknown', { limit: d.limit_megapixels })
    }
    return t(key, {
      limit: d.limit,
      used: d.used,
      requested: d.requested,
      remaining: d.remaining,
      active: d.active,
      open: d.open,
      pages: d.pages,
      current: d.current,
      megapixels: d.megapixels,
      limitMegapixels: d.limit_megapixels,
      count: d.requested ?? d.limit ?? 0,
      time: d.resets_at ? formatTime(d.resets_at, language) : '',
      seconds: d.retry_after_seconds ?? 60,
    })
  }
  const key = `errors.${error.code}`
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
