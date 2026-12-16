import { describe, expect, it } from 'vitest'
import { clampSplit, parseSplit, SPLIT_DEFAULT, SPLIT_MAX, SPLIT_MIN, splitAt } from './split'

describe('review split', () => {
  it('follows the pointer across the container', () => {
    expect(splitAt(600, 100, 1000)).toBe(50)
    expect(splitAt(700, 100, 1000)).toBe(60)
  })

  it('keeps both panels usable', () => {
    expect(splitAt(0, 100, 1000)).toBe(SPLIT_MIN)
    expect(splitAt(5000, 100, 1000)).toBe(SPLIT_MAX)
    expect(clampSplit(Number.NaN)).toBe(SPLIT_DEFAULT)
    expect(splitAt(300, 0, 0)).toBe(SPLIT_DEFAULT)
  })

  it('reads a saved split, ignoring anything that is not a number', () => {
    expect(parseSplit('62')).toBe(62)
    expect(parseSplit('95')).toBe(SPLIT_MAX)
    expect(parseSplit('wide')).toBe(SPLIT_DEFAULT)
    expect(parseSplit(null)).toBe(SPLIT_DEFAULT)
    expect(parseSplit('')).toBe(SPLIT_DEFAULT)
  })
})
