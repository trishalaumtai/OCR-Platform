import { describe, expect, it } from 'vitest'
import { inEnglish, inMalay } from '../test/i18n'
import {
  checkFileBasics,
  describeFileType,
  previewKind,
  sniffFormat,
  supportedFormatsLabel,
  validateSelectedFile,
} from './fileValidation'

const CAPS = {
  supported_extensions: ['bmp', 'jpeg', 'jpg', 'pdf', 'png', 'tif', 'tiff', 'webp'],
  max_upload_mb: 1,
}

const bytes = (...values: number[]) => new Uint8Array(values)
const ascii = (text: string) => new TextEncoder().encode(text)
const file = (name: string, content: Uint8Array<ArrayBuffer> | string) =>
  new File([typeof content === 'string' ? ascii(content) : content], name)

const PNG = bytes(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13)
const JPEG = bytes(0xff, 0xd8, 0xff, 0xe0, 0, 0)

describe('sniffFormat', () => {
  it.each([
    ['png', PNG],
    ['jpeg', JPEG],
    ['bmp', ascii('BM\0\0\0\0')],
    ['tiff', bytes(0x49, 0x49, 0x2a, 0x00)],
    ['tiff', bytes(0x4d, 0x4d, 0x00, 0x2a)],
    ['webp', ascii('RIFF\x24\0\0\0WEBPVP8 ')],
    ['pdf', ascii('%PDF-1.7\n')],
    ['pdf', ascii('\n\n  %PDF-1.4')],
  ])('recognises %s', (format, head) => {
    expect(sniffFormat(head)).toBe(format)
  })

  it('returns null for unknown content', () => {
    expect(sniffFormat(ascii('PK\x03\x04 a zip file'))).toBeNull()
  })
})

describe('checkFileBasics', () => {
  it('rejects unsupported formats with the list of accepted ones', () => {
    expect(inEnglish(checkFileBasics(file('notes.docx', 'x'), CAPS))).toBe(
      'This file format is not supported. Please choose a PDF or an image (PDF, JPG/JPEG, PNG, BMP, TIFF/TIF, WebP).',
    )
    expect(inEnglish(checkFileBasics(file('README', 'x'), CAPS))).toMatch(/not supported/)
  })

  it('rejects empty files', () => {
    expect(inEnglish(checkFileBasics(file('a.pdf', ''), CAPS))).toBe('The selected file is empty.')
  })

  it('rejects files over the limit', () => {
    const big = file('a.pdf', new Uint8Array(1024 * 1024 + 1))
    expect(inEnglish(checkFileBasics(big, CAPS))).toBe(
      'The selected file exceeds the maximum allowed size of 1 MB.',
    )
  })

  it('has a Bahasa Melayu version of every problem', () => {
    expect(inMalay(checkFileBasics(file('a.pdf', ''), CAPS))).toBe('Fail yang dipilih kosong.')
    expect(inMalay(checkFileBasics(file('notes.docx', 'x'), CAPS))).toMatch(
      /^Format fail ini tidak disokong/,
    )
  })

  it('accepts upper-case extensions', () => {
    expect(inEnglish(checkFileBasics(file('SCAN.PNG', PNG), CAPS))).toBeNull()
  })
})

describe('validateSelectedFile', () => {
  it('accepts a file whose content matches its extension', async () => {
    expect(inEnglish(await validateSelectedFile(file('scan.png', PNG), CAPS))).toBeNull()
    expect(inEnglish(await validateSelectedFile(file('photo.jpg', JPEG), CAPS))).toBeNull()
  })

  it('rejects a renamed file', async () => {
    expect(inEnglish(await validateSelectedFile(file('fake.pdf', JPEG), CAPS))).toMatch(
      /^The document could not be opened\. Its content does not match the \.pdf extension/,
    )
  })
})

describe('describing files', () => {
  it.each([
    ['a.pdf', 'PDF document', 'pdf'],
    ['a.JPG', 'JPEG image', 'image'],
    ['a.tif', 'TIFF image', 'image'],
    ['a.webp', 'WebP image', 'image'],
    ['a.docx', '.docx file', 'none'],
    ['noext', 'Unknown file type', 'none'],
  ])('%s is a %s with preview %s', (name, label, kind) => {
    expect(inEnglish(describeFileType(name))).toBe(label)
    expect(previewKind(name)).toBe(kind)
  })

  it('groups extensions into formats in a fixed order', () => {
    expect(supportedFormatsLabel(['webp', 'tif', 'pdf', 'jpg', 'jpeg'])).toBe(
      'PDF, JPG/JPEG, TIFF/TIF, WebP',
    )
  })
})
