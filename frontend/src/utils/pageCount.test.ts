import { describe, expect, it } from 'vitest'
import { countPages, tiffFrames } from './pageCount'

/** A little-endian TIFF with `frames` empty image directories chained together. */
function tiff(frames: number, { loop = false } = {}): DataView {
  const bytes: number[] = [0x49, 0x49, 42, 0, 8, 0, 0, 0]
  for (let index = 0; index < frames; index++) {
    const offset = bytes.length
    const next = index < frames - 1 ? offset + 6 : loop ? 8 : 0
    bytes.push(0, 0, next & 0xff, (next >> 8) & 0xff, 0, 0)
  }
  return new DataView(new Uint8Array([...bytes, ...new Array(16).fill(0)]).buffer)
}

describe('page counts in the browser', () => {
  it('counts one page per TIFF frame', () => {
    expect(tiffFrames(tiff(1))).toBe(1)
    expect(tiffFrames(tiff(4))).toBe(4)
  })

  it('gives up on a broken or looping TIFF instead of guessing', () => {
    expect(tiffFrames(tiff(3, { loop: true }))).toBeNull()
    expect(tiffFrames(new DataView(new Uint8Array([0x49, 0x49, 42, 0]).buffer))).toBeNull()
    expect(
      tiffFrames(new DataView(new Uint8Array([0x4d, 0x5a, 0, 0, 0, 0, 0, 0]).buffer)),
    ).toBeNull()
  })

  it('counts other images as one page', async () => {
    expect(await countPages(new File([new Uint8Array(10)], 'scan.png'))).toBe(1)
    expect(await countPages(new File([new Uint8Array(10)], 'notes.docx'))).toBeNull()
  })
})
