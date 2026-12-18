import { describe, expect, it } from 'vitest'
import { defaultTranslationTarget, detectLanguage } from './documentLanguage'

const MALAY = 'Murid perlu menyapu gam pada bahagian belakang kertas dan menampalnya pada kad ini.'
const ENGLISH = 'The reading room opens at nine and members must return the books to the desk.'

describe('document language', () => {
  it('tells Malay from English by their common words', () => {
    expect(detectLanguage(MALAY)).toBe('ms')
    expect(detectLanguage(ENGLISH)).toBe('en')
    expect(detectLanguage('12345 ABC-1 99.50')).toBe('other')
  })

  it('translates into the other language by default (finding 3.4)', () => {
    // An English interface on a Malay page used to default to Malay, the page's own language.
    expect(defaultTranslationTarget(MALAY, 'en')).toBe('en')
    expect(defaultTranslationTarget(ENGLISH, 'en')).toBe('ms')
    expect(defaultTranslationTarget(ENGLISH, 'ms')).toBe('ms')
    // Neither language: the other one from the interface, as before.
    expect(defaultTranslationTarget('12345', 'en')).toBe('ms')
    expect(defaultTranslationTarget('12345', 'ms')).toBe('en')
  })
})
