/**
 * Client-side checks on a selected file, for instant feedback.
 *
 * The backend repeats every check (and a few more) because anything running in the
 * browser can be bypassed. These rules mirror backend/app/services/file_service.py.
 */
import type { OcrCapabilities } from '../types/ocr'
import { fileExtension } from './format'

/** Extension → format, as the OCR service understands it. */
const EXTENSION_FORMATS: Record<string, string> = {
  pdf: 'pdf',
  jpg: 'jpeg',
  jpeg: 'jpeg',
  png: 'png',
  bmp: 'bmp',
  tif: 'tiff',
  tiff: 'tiff',
  webp: 'webp',
}

const FORMAT_LABELS: Record<string, { short: string; long: string }> = {
  pdf: { short: 'PDF', long: 'PDF document' },
  jpeg: { short: 'JPG/JPEG', long: 'JPEG image' },
  png: { short: 'PNG', long: 'PNG image' },
  bmp: { short: 'BMP', long: 'BMP image' },
  tiff: { short: 'TIFF/TIF', long: 'TIFF image' },
  webp: { short: 'WebP', long: 'WebP image' },
}

/** How the preview can show a file. TIFF is 'image': it is tried, and falls back if the browser can't. */
export type PreviewKind = 'pdf' | 'image' | 'none'

export function formatOf(fileName: string): string | null {
  return EXTENSION_FORMATS[fileExtension(fileName)] ?? null
}

export function previewKind(fileName: string): PreviewKind {
  const format = formatOf(fileName)
  if (!format) return 'none'
  return format === 'pdf' ? 'pdf' : 'image'
}

/** "PDF document", "PNG image", or ".docx file" for anything unsupported. */
export function describeFileType(fileName: string): string {
  const format = formatOf(fileName)
  if (format) return FORMAT_LABELS[format].long
  const extension = fileExtension(fileName)
  return extension ? `.${extension} file` : 'Unknown file type'
}

/** "PDF, JPG/JPEG, PNG, BMP, TIFF/TIF, WebP" from the backend's list of extensions. */
export function supportedFormatsLabel(extensions: string[]): string {
  const formats = [...new Set(extensions.map((ext) => EXTENSION_FORMATS[ext]).filter(Boolean))]
  const order = Object.keys(FORMAT_LABELS)
  formats.sort((a, b) => order.indexOf(a) - order.indexOf(b))
  return formats.map((format) => FORMAT_LABELS[format].short).join(', ')
}

/** Identify a format from the file's first bytes, like the backend's sniff_format. */
export function sniffFormat(head: Uint8Array): string | null {
  const startsWith = (...bytes: number[]) => bytes.every((b, i) => head[i] === b)
  if (startsWith(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)) return 'png'
  if (startsWith(0xff, 0xd8, 0xff)) return 'jpeg'
  if (startsWith(0x42, 0x4d)) return 'bmp'
  if (startsWith(0x49, 0x49, 0x2a, 0x00) || startsWith(0x4d, 0x4d, 0x00, 0x2a)) return 'tiff'
  const ascii = (from: number, to: number) => String.fromCharCode(...head.slice(from, to))
  if (ascii(0, 4) === 'RIFF' && ascii(8, 12) === 'WEBP') return 'webp'
  // PDF readers accept a little junk before the header, within the first 1 KB.
  if (ascii(0, Math.min(head.length, 1024)).includes('%PDF-')) return 'pdf'
  return null
}

/** Name, extension and size checks. Returns a message for the user, or null if the file is fine. */
export function checkFileBasics(
  file: File,
  capabilities: Pick<OcrCapabilities, 'supported_extensions' | 'max_upload_mb'>,
): string | null {
  const extension = fileExtension(file.name)
  if (!capabilities.supported_extensions.includes(extension)) {
    return `This file format is not supported. Please choose a PDF or an image (${supportedFormatsLabel(
      capabilities.supported_extensions,
    )}).`
  }
  if (file.size === 0) return 'The selected file is empty.'
  if (file.size > capabilities.max_upload_mb * 1024 * 1024) {
    return `The selected file exceeds the maximum allowed size of ${capabilities.max_upload_mb} MB.`
  }
  return null
}

/** All client-side checks, including reading the first 1 KB to confirm the content matches the extension. */
export async function validateSelectedFile(
  file: File,
  capabilities: Pick<OcrCapabilities, 'supported_extensions' | 'max_upload_mb'>,
): Promise<string | null> {
  const basic = checkFileBasics(file, capabilities)
  if (basic) return basic

  let head: Uint8Array
  try {
    head = new Uint8Array(await file.slice(0, 1024).arrayBuffer())
  } catch {
    return 'The document could not be opened. It may have been moved or deleted.'
  }
  const expected = formatOf(file.name)
  if (sniffFormat(head) !== expected) {
    return `The document could not be opened. Its content does not match the .${fileExtension(
      file.name,
    )} extension, so it may be damaged or renamed.`
  }
  return null
}
