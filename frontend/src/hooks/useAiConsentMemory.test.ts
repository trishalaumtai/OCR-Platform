import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  AI_CONSENT_STORAGE_KEY,
  isAiConsentRemembered,
  setAiConsentRemembered,
} from './useAiConsentMemory'

/** The tests run without a browser: a minimal localStorage stands in. */
function fakeStorage() {
  const items = new Map<string, string>()
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
    removeItem: (key: string) => void items.delete(key),
  }
}

describe('remembered AI consent ("Don\'t ask me again")', () => {
  let storage: ReturnType<typeof fakeStorage>
  beforeEach(() => {
    storage = fakeStorage()
    vi.stubGlobal('window', { localStorage: storage })
  })
  afterEach(() => vi.unstubAllGlobals())

  it('is off until chosen, stores only "always", and can be turned off again', () => {
    expect(isAiConsentRemembered()).toBe(false)
    setAiConsentRemembered(true)
    expect(isAiConsentRemembered()).toBe(true)
    expect(storage.getItem(AI_CONSENT_STORAGE_KEY)).toBe('always')
    setAiConsentRemembered(false)
    expect(isAiConsentRemembered()).toBe(false)
    expect(storage.getItem(AI_CONSENT_STORAGE_KEY)).toBeNull()
  })

  it('ignores any other stored value', () => {
    storage.setItem(AI_CONSENT_STORAGE_KEY, 'yes')
    expect(isAiConsentRemembered()).toBe(false)
  })

  it('asks every time when storage is not available', () => {
    vi.stubGlobal('window', {})
    expect(isAiConsentRemembered()).toBe(false)
    expect(() => setAiConsentRemembered(true)).not.toThrow()
  })
})
