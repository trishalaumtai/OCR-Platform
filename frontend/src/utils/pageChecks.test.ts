import { describe, expect, it } from 'vitest'
import type { OcrElement, OcrPage } from '../types/ocr'
import { attentionReasons, pageQuality } from './pageChecks'

function element(partial: Partial<OcrElement>): OcrElement {
  return {
    type: 'Text',
    text: 'Hello',
    bbox: { xmin: 0.1, ymin: 0.1, xmax: 0.5, ymax: 0.2 },
    description: '',
    confidence: null,
    image_url: null,
    ocr_source: 'nemotron-parse',
    raw_type: null,
    truncated: false,
    ...partial,
  } as OcrElement
}

function page(elements: OcrElement[], quality: OcrPage['quality'] = 'ok'): OcrPage {
  return {
    page_number: 0,
    text_layer_available: false,
    trimmed: null,
    quality,
    elements,
  } as OcrPage
}

const TABLE = (total: string) => String.raw`\begin{tabular}{lrrr}
 & A & B & Total \\
One & 1,000 & 2,000 & ${total} \\
Two & 10 & 20 & 30 \\
Three & 5 & 5 & 10 \\
\end{tabular}`

describe('page badge', () => {
  it('looks good when the service says ok and every check passes', () => {
    const p = page([element({}), element({ type: 'Table', text: TABLE('3,000') })])
    expect(attentionReasons(p)).toEqual([])
    expect(pageQuality(p)).toBe('ok')
  })

  it('asks for a check when a total does not add up, and not after it is corrected', () => {
    const wrong = page([element({ type: 'Table', text: TABLE('2,000') })])
    expect(attentionReasons(wrong)).toEqual(['sums'])
    expect(pageQuality(wrong)).toBe('review')
    const corrected = page([element({ type: 'Table', text: TABLE('3,000') })])
    expect(pageQuality(corrected)).toBe('ok')
  })

  it('asks for a check on low confidence or cut-off text, and keeps the service verdict', () => {
    expect(attentionReasons(page([element({ confidence: 0.4 })]))).toEqual(['lowConfidence'])
    expect(attentionReasons(page([element({ truncated: true })]))).toEqual(['cutOff'])
    expect(attentionReasons(page([element({})], 'review'))).toEqual(['service'])
    expect(pageQuality(page([], 'empty'))).toBe('empty')
  })
})
