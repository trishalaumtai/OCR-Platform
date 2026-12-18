import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ConsentDialog } from '../components/ai/ConsentDialog'
import { el, pageOf, resultOf } from '../test/fixtures'
import type { AssistantStatus } from '../types/assistant'
import type { ReviewSuggestion } from '../types/aiTools'
import {
  CONSENT_CLOSED,
  consentedRequest,
  consentReducer,
  orderSuggestions,
  sentScope,
  suggestionEdit,
  taskActive,
  taskErrorKey,
  taskProgress,
  translationText,
  type AiRunDraft,
  type ConsentAction,
  type ConsentFlow,
  rememberedRequest,
} from './aiTools'
import { applyEdits } from './edits'

const draft: AiRunDraft = { tool: 'question', params: { question: 'When is it due?' } }
const run = (...actions: ConsentAction[]): ConsentFlow =>
  actions.reduce(consentReducer, CONSENT_CLOSED)

const status: AssistantStatus = {
  enabled: true,
  available: true,
  mode: 'live',
  provider: 'ollama',
  model: 'qwen3',
  reason: null,
  max_message_chars: 2000,
  max_context_chars: 12000,
  model_location: 'platform_server',
}

const noop = () => undefined
const dialog = (flow: ConsentFlow) =>
  renderToStaticMarkup(
    <ConsentDialog
      flow={flow}
      status={status}
      pageCount={3}
      sending={false}
      onAgree={noop}
      onRemember={noop}
      onCancel={noop}
      onConfirm={noop}
    />,
  )

describe('consent before every AI run', () => {
  it('sends nothing until the box is ticked and "Send and run" is pressed', () => {
    expect(consentedRequest(CONSENT_CLOSED, 'en')).toBeNull()
    // Dialog open, box not ticked: nothing may be sent.
    const asking = run({ type: 'ask', draft })
    expect(asking).toEqual({ phase: 'asking', draft, agreed: false, remember: false })
    expect(consentedRequest(asking, 'en')).toBeNull()
    // Ticked, then unticked again: still nothing.
    expect(
      consentedRequest(
        run(
          { type: 'ask', draft },
          { type: 'agree', agreed: true },
          { type: 'agree', agreed: false },
        ),
        'en',
      ),
    ).toBeNull()
    // Ticked: the request carries consent: true and the language.
    const agreed = run({ type: 'ask', draft }, { type: 'agree', agreed: true })
    expect(consentedRequest(agreed, 'ms')).toEqual({
      tool: 'question',
      consent: true,
      language: 'ms',
      params: { question: 'When is it due?' },
    })
  })

  it('asks again for every run: the box always starts unticked', () => {
    const sent = run({ type: 'ask', draft }, { type: 'agree', agreed: true }, { type: 'sent' })
    expect(sent).toBe(CONSENT_CLOSED)
    expect(consentReducer(sent, { type: 'ask', draft })).toMatchObject({ agreed: false })
    expect(run({ type: 'ask', draft }, { type: 'agree', agreed: true }, { type: 'cancel' })).toBe(
      CONSENT_CLOSED,
    )
    // Ticking with no dialog open does nothing.
    expect(consentReducer(CONSENT_CLOSED, { type: 'agree', agreed: true })).toBe(CONSENT_CLOSED)
  })

  it('offers "Don\'t ask me again", unticked and available from the start (finding 3.3)', () => {
    const asking = run({ type: 'ask', draft })
    expect(dialog(asking)).toMatch(/data-testid="consent-remember"/)
    expect(dialog(asking)).not.toMatch(/<input[^>]*disabled=""[^>]*data-testid="consent-remember"/)
    const agreed = run({ type: 'ask', draft }, { type: 'agree', agreed: true })
    expect(dialog(agreed)).not.toMatch(/<input[^>]*disabled=""[^>]*data-testid="consent-remember"/)
    expect(dialog(agreed)).toContain('Don’t ask me again in this browser')
    // Ticking it alone sends nothing; each new dialog starts with it unticked.
    const remembering = run({ type: 'ask', draft }, { type: 'remember', remember: true })
    expect(consentedRequest(remembering, 'en')).toBeNull()
    expect(consentReducer(CONSENT_CLOSED, { type: 'ask', draft })).toMatchObject({
      remember: false,
    })
  })

  it('a remembered consent sends the same request as a ticked box', () => {
    const agreed = run({ type: 'ask', draft }, { type: 'agree', agreed: true })
    expect(rememberedRequest(draft, 'ms')).toEqual(consentedRequest(agreed, 'ms'))
  })

  it('renders a labelled dialog with the box unticked and "Send and run" disabled', () => {
    expect(dialog(CONSENT_CLOSED)).toBe('')
    const html = dialog(run({ type: 'ask', draft }))
    expect(html).toContain('<dialog')
    expect(html).toMatch(/aria-labelledby="[^"]+"/)
    expect(html).toContain('Send and run')
    expect(html).toMatch(/<input[^>]*type="checkbox"(?![^>]*checked)[^>]*>/)
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*data-testid="consent-confirm"/)
    expect(html).toContain('only the pages of this document most relevant to your request')
    expect(html).toContain('this platform’s own server')
    expect(html).toContain('Nothing is sent to outside AI providers.')
    expect(html).toContain('Nothing in your document changes unless you accept a suggestion.')

    const ticked = dialog(run({ type: 'ask', draft }, { type: 'agree', agreed: true }))
    expect(ticked).not.toMatch(/<button[^>]*disabled=""[^>]*data-testid="consent-confirm"/)
  })

  it('says how much of the document is sent', () => {
    expect(sentScope({ tool: 'summary', params: { length: 'short' } }, 4)).toEqual({
      kind: 'all',
      pages: 4,
    })
    expect(sentScope({ tool: 'find', params: { request: 'dates' } }, 4)).toEqual({
      kind: 'relevant',
    })
    expect(sentScope({ tool: 'review', params: { pages: [2] } }, 4)).toEqual({
      kind: 'pages',
      pages: [2],
    })
    expect(sentScope({ tool: 'review', params: { pages: null } }, 4)).toEqual({
      kind: 'all',
      pages: 4,
    })
    const html = dialog(
      run({
        type: 'ask',
        draft: { tool: 'translation', params: { target: 'ms', source: 'auto' } },
      }),
    )
    expect(html).toContain('all 3 pages')
  })
})

describe('OCR review suggestions', () => {
  const result = resultOf([
    pageOf(0, [el('Title', 'Annual Reprot'), el('Text', 'The rnodel was tested twice.')]),
    pageOf(1, [el('Picture', ''), el('Text', 'Second page')]),
  ])
  const suggestion = (patch: Partial<ReviewSuggestion>): ReviewSuggestion => ({
    id: 's1',
    page: 0,
    element: 1,
    original: 'rnodel',
    suggestion: 'model',
    reason: 'character',
    status: 'pending',
    ...patch,
  })

  it('applies an accepted suggestion as an ordinary correction of that element', () => {
    const edit = suggestionEdit(result, suggestion({}))
    expect(edit).toEqual({ key: '0:1', text: 'The model was tested twice.' })
    // Through the existing mechanism: the original result is untouched, the reviewed copy changes.
    const corrected = applyEdits(result, { [edit!.key]: edit!.text })
    expect(corrected.pages[0].elements[1].text).toBe('The model was tested twice.')
    expect(result.pages[0].elements[1].text).toBe('The rnodel was tested twice.')
  })

  it('works on the text as corrected so far, and replaces one occurrence only', () => {
    const edited = applyEdits(result, { '0:0': 'Annual Reprot Reprot' })
    expect(
      suggestionEdit(edited, suggestion({ element: 0, original: 'Reprot', suggestion: 'Report' })),
    ).toEqual({
      key: '0:0',
      text: 'Annual Report Reprot',
    })
  })

  it('does not apply when it no longer fits (text changed, element gone, picture, no change)', () => {
    const fixed = applyEdits(result, { '0:1': 'The model was tested twice.' })
    expect(suggestionEdit(fixed, suggestion({}))).toBeNull()
    expect(suggestionEdit(result, suggestion({ element: 9 }))).toBeNull()
    expect(suggestionEdit(result, suggestion({ page: 1, element: 0, original: '' }))).toBeNull()
    expect(suggestionEdit(result, suggestion({ suggestion: 'rnodel' }))).toBeNull()
  })

  it('lists pending suggestions first, then by page and position', () => {
    const ordered = orderSuggestions([
      suggestion({ id: 'a', status: 'accepted', page: 0, element: 0 }),
      suggestion({ id: 'b', page: 1, element: 0 }),
      suggestion({ id: 'c', page: 0, element: 2 }),
      suggestion({ id: 'd', status: 'rejected', page: 0, element: 1 }),
    ])
    expect(ordered.map((s) => s.id)).toEqual(['c', 'b', 'a', 'd'])
  })
})

describe('tasks', () => {
  it('knows which tasks are still running, and their real progress', () => {
    expect(taskActive({ status: 'queued' })).toBe(true)
    expect(taskActive({ status: 'running' })).toBe(true)
    expect(taskActive({ status: 'done' })).toBe(false)
    expect(taskProgress({ progress: { done: 7, total: 4 } })).toEqual({ done: 4, total: 4 })
    expect(taskProgress({ progress: { done: 0, total: 0 } })).toEqual({ done: 0, total: 0 })
  })

  it('explains known failure codes and falls back for others', () => {
    expect(taskErrorKey('assistant_timeout')).toBe('aiTools.errors.assistant_timeout')
    expect(taskErrorKey('interrupted')).toBe('aiTools.errors.interrupted')
    expect(taskErrorKey('brand_new')).toBe('aiTools.errors.generic')
    expect(taskErrorKey(null)).toBe('aiTools.errors.generic')
  })

  it('builds the plain text of a translation page by page', () => {
    expect(
      translationText(
        [
          { page: 0, text: '# Tajuk\n\nPerenggan.' },
          { page: 1, text: 'Dua ' },
        ],
        (page) => `Page ${page}`,
      ),
    ).toBe('Page 1\n\n# Tajuk\n\nPerenggan.\n\nPage 2\n\nDua')
  })
})
