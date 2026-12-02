/** Vitest set-up: load every dictionary, so tests can render text in any language synchronously. */
import { i18nReady, loadLanguage, SUPPORTED_LANGUAGES } from '../i18n/i18n'

await i18nReady
await Promise.all(SUPPORTED_LANGUAGES.map((language) => loadLanguage(language)))
