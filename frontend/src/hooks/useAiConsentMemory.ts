import { useSyncExternalStore } from 'react'

/**
 * localStorage key for "Don't ask me again" on the AI tools' consent dialog: the value is
 * "always" or nothing. No document, text or personal data is stored. Remembered in this browser
 * only; the Privacy page turns asking back on.
 */
export const AI_CONSENT_STORAGE_KEY = 'ocr-platform.ai-consent'

const listeners = new Set<() => void>()

/** Whether the user chose not to be asked again in this browser. */
export function isAiConsentRemembered(): boolean {
  try {
    return window.localStorage.getItem(AI_CONSENT_STORAGE_KEY) === 'always'
  } catch {
    return false // storage disabled: ask every time
  }
}

export function setAiConsentRemembered(remembered: boolean): void {
  try {
    if (remembered) window.localStorage.setItem(AI_CONSENT_STORAGE_KEY, 'always')
    else window.localStorage.removeItem(AI_CONSENT_STORAGE_KEY)
  } catch {
    // not remembered: the dialog keeps asking, which is the safe side
  }
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  // Another tab changed it.
  const onStorage = (event: StorageEvent) => {
    if (event.key === AI_CONSENT_STORAGE_KEY || event.key === null) listener()
  }
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', onStorage)
  }
}

/** Live value of `isAiConsentRemembered`, for the Privacy page. */
export function useAiConsentRemembered(): boolean {
  return useSyncExternalStore(subscribe, isAiConsentRemembered, () => false)
}
