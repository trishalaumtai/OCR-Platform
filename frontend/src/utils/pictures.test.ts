import { describe, expect, it } from 'vitest'
import type { OcrElement } from '../types/ocr'
import { isTinyPicture, pictureText } from './pictures'

function picture(box: [number, number, number, number], text = ''): OcrElement {
  const [xmin, ymin, xmax, ymax] = box
  return {
    type: 'Picture',
    text,
    bbox: { xmin, ymin, xmax, ymax },
    description: '',
    confidence: null,
    image_url: '/media/j/picture_0.png',
    ocr_source: 'nemotron-parse',
    raw_type: null,
    truncated: false,
  } as OcrElement
}

describe('pictures (finding 3.5)', () => {
  it('treats a small icon as noise and keeps logos and figures', () => {
    expect(isTinyPicture(picture([0.1, 0.1, 0.12, 0.14]))).toBe(true) // an icon
    expect(isTinyPicture(picture([0.1, 0.1, 0.13, 0.164]))).toBe(true) // the largest icon seen
    expect(isTinyPicture(picture([0.1, 0.1, 0.262, 0.137]))).toBe(false) // a logo
    expect(isTinyPicture(picture([0.1, 0.1, 0.5, 0.4]))).toBe(false) // a figure
  })

  it('drops text read inside a picture when it is only symbols', () => {
    expect(pictureText(picture([0, 0, 1, 1], '?'))).toBe('')
    expect(pictureText(picture([0, 0, 1, 1], '• → ?'))).toBe('')
    expect(pictureText(picture([0, 0, 1, 1], 'EN'))).toBe('EN')
    expect(pictureText(picture([0, 0, 1, 1], 'Jualan 2024'))).toBe('Jualan 2024')
  })
})
