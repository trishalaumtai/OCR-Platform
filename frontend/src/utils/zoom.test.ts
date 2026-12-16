import { describe, expect, it } from 'vitest'
import {
  anchoredScroll,
  clampZoom,
  fitScale,
  MAX_ZOOM,
  MIN_ZOOM,
  nextZoom,
  wheelZoom,
} from './zoom'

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

describe('wheel zoom', () => {
  it('zooms in when scrolling up and out when scrolling down', () => {
    expect(wheelZoom(1, -100)).toBeGreaterThan(1.2)
    expect(wheelZoom(1, 100)).toBeLessThan(0.85)
  })

  it('treats huge wheel jumps like one notch and stays within the limits', () => {
    expect(wheelZoom(1, -5000)).toBe(wheelZoom(1, -100))
    expect(wheelZoom(MAX_ZOOM, -100)).toBe(MAX_ZOOM)
    expect(wheelZoom(MIN_ZOOM, 100)).toBe(MIN_ZOOM)
    expect(clampZoom(10)).toBe(MAX_ZOOM)
  })

  it('keeps the point under the cursor in place', () => {
    // Cursor 100px into the viewport, scrolled 200px: that point is at 300 in the content.
    // Doubling the content moves it to 600, so the scroll must become 500.
    expect(anchoredScroll(200, 100, 2)).toBe(500)
    expect(anchoredScroll(0, 50, 0.5)).toBe(0)
  })
})
