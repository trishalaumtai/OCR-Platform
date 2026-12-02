import { describe, expect, it } from 'vitest'
import { bboxToPercentStyle, usableBBox } from './bbox'

describe('usableBBox', () => {
  it('accepts a normal box', () => {
    const box = { xmin: 0.1, ymin: 0.2, xmax: 0.9, ymax: 0.4 }
    expect(usableBBox(box)).toEqual(box)
  })

  it('clamps tiny rounding overshoots to the page', () => {
    expect(usableBBox({ xmin: -0.01, ymin: 0, xmax: 1.01, ymax: 0.5 })).toEqual({
      xmin: 0,
      ymin: 0,
      xmax: 1,
      ymax: 0.5,
    })
  })

  it.each([
    ['missing', null],
    ['NaN', { xmin: Number.NaN, ymin: 0, xmax: 1, ymax: 1 }],
    ['infinite', { xmin: 0, ymin: 0, xmax: Infinity, ymax: 1 }],
    ['pixel coordinates', { xmin: 10, ymin: 20, xmax: 300, ymax: 400 }],
    ['reversed', { xmin: 0.8, ymin: 0.2, xmax: 0.1, ymax: 0.4 }],
    ['zero-sized', { xmin: 0.5, ymin: 0.5, xmax: 0.5, ymax: 0.6 }],
  ])('rejects a %s box', (_, box) => {
    expect(usableBBox(box as never)).toBeNull()
  })
})

describe('bboxToPercentStyle', () => {
  it('turns fractions into CSS percentages that scale with the page', () => {
    expect(bboxToPercentStyle({ xmin: 0.08, ymin: 0.18, xmax: 0.8, ymax: 0.4 })).toEqual({
      left: '8%',
      top: '18%',
      width: '72%',
      height: '22%',
    })
  })
})
