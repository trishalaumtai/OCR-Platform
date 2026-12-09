/** Small, hand-built OCR results for unit tests (the frontend never imports backend fixtures). */
import type {
  ElementType,
  OcrElement,
  OcrPage,
  OcrResult,
  ProcessDocumentResponse,
} from '../types/ocr'

export const el = (
  type: ElementType,
  text: string,
  extra: Partial<OcrElement> = {},
): OcrElement => ({
  type,
  text,
  bbox: { xmin: 0.1, ymin: 0.1, xmax: 0.5, ymax: 0.2 },
  description: '',
  confidence: null,
  image_url: null,
  ocr_source: 'nemotron-parse',
  raw_type: null,
  truncated: false,
  ...extra,
})

export const pageOf = (page_number: number, elements: OcrElement[]): OcrPage => ({
  page_number,
  text_layer_available: false,
  trimmed: null,
  quality: 'ok',
  elements,
})

export const resultOf = (pages: OcrPage[]): OcrResult => ({
  document_name: 'sample.pdf',
  page_count: pages.length,
  mode_used: 'auto',
  job_id: 'job-1',
  pages,
  parser: null,
  parser_version: null,
  warnings: [],
})

export const TABLE_LATEX = String.raw`\begin{tabular}{|l|r|}
\hline
Item & Quantity \\
\hline
Pencil & 40 \\
\end{tabular}`

/** Title, paragraph, table and picture on page 1; a list item and a formula on page 2. */
export const SAMPLE = resultOf([
  pageOf(0, [
    el('Title', 'Supplies Order'),
    el('Text', 'Ordered for the spring term.'),
    el('Table', TABLE_LATEX),
    el('Picture', '', { description: 'A school logo' }),
  ]),
  pageOf(1, [
    el('Text', 'Check stock', { raw_type: 'List-item' }),
    el('Formula', String.raw`\(a+b\)`),
  ]),
])

export const responseOf = (result: OcrResult, simulated = true): ProcessDocumentResponse => ({
  status: 'completed',
  source: simulated ? 'mock' : 'live',
  simulated,
  notice: null,
  mock_scenario: simulated ? 'table' : null,
  goal: 'editable_copy',
  options: { mode: null, engine: null, describe_pictures: false, include_crops: false },
  expert_overrides_used: false,
  uploaded_file: {
    filename: 'Invoice March.pdf',
    content_type: 'application/pdf',
    size_bytes: 10,
    detected_format: 'pdf',
  },
  result,
  job_id: 'job-1',
  corrections: {},
  expires_at: '2026-01-02T12:00:00.000000Z',
})
