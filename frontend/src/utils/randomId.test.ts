import { afterEach, describe, expect, it, vi } from 'vitest'
import { randomId } from './randomId'

describe('randomId', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('works on a plain-HTTP page, where crypto.randomUUID does not exist', () => {
    vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
    const a = randomId()
    const b = randomId()
    expect(a).toMatch(/^[0-9a-f]{32}$/)
    expect(a).not.toBe(b)
  })

  it('uses crypto.randomUUID when it is there', () => {
    expect(randomId()).toMatch(/^[0-9a-f-]{36}$/)
  })
})
