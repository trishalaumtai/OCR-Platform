import { describe, expect, it } from 'vitest'
import { fitScale, MAX_ZOOM, MIN_ZOOM, nextZoom } from './zoom'

describe('nextZoom', () => {
  it('steps through the zoom levels', () => {
    expect(nextZoom(1, 1)).toBe(1.25)
    expect(nextZoom(1, -1)).toBe(0.75)
  })

  it('stops at the limits', () => {
    expect(nextZoom(MAX_ZOOM, 1)).toBe(MAX_ZOOM)
    expect(nextZoom(MIN_ZOOM, -1)).toBe(MIN_ZOOM)
  })
})

describe('fitScale', () => {
  it('fits by the limiting side and keeps the aspect ratio', () => {
    // A4 portrait page into a wide area: height limits.
    expect(fitScale({ width: 595, height: 842 }, { width: 1000, height: 421 })).toBeCloseTo(0.5)
    // Wide image into a tall area: width limits.
    expect(fitScale({ width: 2000, height: 500 }, { width: 500, height: 1000 })).toBe(0.25)
  })

  it('does not upscale small images unless allowed', () => {
    expect(fitScale({ width: 100, height: 100 }, { width: 400, height: 400 }, false)).toBe(1)
    expect(fitScale({ width: 100, height: 100 }, { width: 400, height: 400 })).toBe(4)
  })

  it('falls back to 1 before anything is measured', () => {
    expect(fitScale({ width: 100, height: 100 }, { width: 0, height: 0 })).toBe(1)
  })
})
