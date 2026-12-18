import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  isNewVersion,
  resetNewVersion,
  subscribeNewVersion,
  watchForNewVersion,
} from './newVersion'

afterEach(() => resetNewVersion())

describe('new version notice', () => {
  it('is raised when a file of this build fails to load, and tells listeners once', () => {
    const target = new EventTarget() as unknown as Window
    watchForNewVersion(target)
    const listener = vi.fn()
    const stop = subscribeNewVersion(listener)
    expect(isNewVersion()).toBe(false)
    target.dispatchEvent(new Event('vite:preloadError'))
    target.dispatchEvent(new Event('vite:preloadError'))
    expect(isNewVersion()).toBe(true)
    expect(listener).toHaveBeenCalledTimes(1)
    stop()
  })
})
