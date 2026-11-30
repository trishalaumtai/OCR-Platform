import type { OcrEngine, OcrMode } from '../types/ocr'

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function fileExtension(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : ''
}

export const MODE_LABELS: Record<OcrMode, { label: string; hint: string }> = {
  auto: {
    label: 'Auto',
    hint: 'Model reads every page; a PDF text layer is used where it agrees with the model.',
  },
  force_ocr: {
    label: 'Force OCR',
    hint: 'Ignore any PDF text layer and read every page visually.',
  },
  text_layer: {
    label: 'Text layer only',
    hint: 'Read digital PDFs from their embedded text. No tables or pictures on those pages.',
  },
}

export const ENGINE_LABELS: Record<OcrEngine, { label: string; hint: string }> = {
  auto: { label: 'Auto', hint: 'nemotron-parse, falling back to nemoretriever-ocr on failure.' },
  'nemotron-parse': { label: 'nemotron-parse', hint: 'Layout, text, tables and formulas.' },
  'nemoretriever-ocr': { label: 'nemoretriever-ocr', hint: 'Text with confidence scores.' },
}
