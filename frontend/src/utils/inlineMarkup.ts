/**
 * Inline markup the OCR service passes through (its contract: "Inline markup nemotron-parse emits
 * (`**bold**`, `<sup>`) passes through"), e.g. "**TAX INVOICE**" or "_**Total:**_**RM 45.00**_".
 * The platform shows and exports text elements and table cells as plain text, so the markers are
 * removed when a result arrives. Same rules as the backend (`strip_inline_markup` in
 * backend/app/services/exports/common.py): only paired markers around non-space text, never inside
 * words (snake_case), never escaped (\_), and never in formulas or table LaTeX (cells are cleaned
 * when the table is parsed).
 */
import type { ProcessDocumentResponse } from '../types/ocr'

const MARKUP_TAGS = /<\/?(?:b|i|u|em|strong|sup|sub)\s*>/gi
const UNDERSCORE_ITALIC = /(?<![\w\\])_(?=[^\s_])([^_\n]*?[^\s_\\])_(?![A-Za-z0-9])/g
const DOUBLE_STAR = /\*\*(?=[^\s*])([^\n]*?[^\s*\\])\*\*/g
const DOUBLE_UNDERSCORE = /(?<![\w\\])__(?=[^\s_])([^\n]*?[^\s_\\])__(?!\w)/g
const STAR_ITALIC = /(?<![\w*\\])\*(?=[^\s*])([^*\n]*?[^\s*\\])\*(?![\w*])/g
const TRAILING_UNDERSCORE = /(?<=[^\s_\\])_$/gm
/** Nothing but bold stars ("**", "****"): a blank cell the OCR marked bold. Same rule as the backend. */
const ONLY_STARS = /^\s*\*\*[*\s]*$/

/** "**TAX INVOICE**" → "TAX INVOICE"; "_**Total:**_**RM 45.00**_" → "Total:RM 45.00". */
export function stripInlineMarkup(text: string): string {
  if (!/[*_<]/.test(text)) return text
  const before = text
  let out = text.replace(MARKUP_TAGS, '').replace(UNDERSCORE_ITALIC, '$1')
  for (let i = 0; i < 3; i++) {
    const changed = out
      .replace(DOUBLE_STAR, '$1')
      .replace(DOUBLE_UNDERSCORE, '$1')
      .replace(STAR_ITALIC, '$1')
    if (changed === out) break
    out = changed
  }
  if (out !== before) out = out.replace(TRAILING_UNDERSCORE, '')
  return ONLY_STARS.test(out) ? '' : out
}

/** The response with every text element's markup removed (formulas and tables untouched). */
export function withPlainText(response: ProcessDocumentResponse): ProcessDocumentResponse {
  return {
    ...response,
    result: {
      ...response.result,
      pages: response.result.pages.map((page) => ({
        ...page,
        elements: page.elements.map((element) =>
          element.type === 'Formula' || element.type === 'Table' || !element.text
            ? element
            : { ...element, text: stripInlineMarkup(element.text) },
        ),
      })),
    },
  }
}
