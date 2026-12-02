import { describe, expect, it } from 'vitest'
import { mediaUrl } from './media'

describe('mediaUrl', () => {
  it('maps service crop paths to the platform proxy', () => {
    expect(mediaUrl('/media/job-1/picture_0.png', 'http://api')).toBe(
      'http://api/ocr/media/job-1/picture_0.png',
    )
  })

  it.each([
    [null],
    [''],
    ['https://evil.example/media/a/picture_0.png'],
    ['/media/a/../b/picture_0.png'],
    ['/media/a/secret.txt'],
    ['javascript:alert(1)'],
  ])('ignores %s', (url) => {
    expect(mediaUrl(url, 'http://api')).toBeNull()
  })
})
