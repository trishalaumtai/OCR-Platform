import { afterEach, describe, expect, it, vi } from 'vitest'
import { API_BASE_URL, ApiError, sendAssistantMessage } from './api'

const okReply = {
  reply: 'Hello',
  language: 'en',
  mode: 'live',
  provider: 'ollama',
  model: null,
  document_context_used: false,
  document_context_truncated: false,
}

afterEach(() => vi.unstubAllGlobals())

describe('sendAssistantMessage', () => {
  it('posts to the platform backend only, with no model settings in the body', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(okReply), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await sendAssistantMessage({
      message: 'Hi',
      language: 'ms',
      history: [],
      include_document_context: false,
    })
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe(`${API_BASE_URL}/assistant/chat`)
    expect(url).not.toContain('11434')
    const body = JSON.parse(String(init.body))
    expect(Object.keys(body).sort()).toEqual([
      'history',
      'include_document_context',
      'language',
      'message',
    ])
    expect(body.language).toBe('ms')
  })

  it('turns a backend error into an ApiError with its code', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              error: { code: 'assistant_unreachable', message: 'Unavailable' },
            }),
            { status: 503 },
          ),
      ),
    )
    const error = await sendAssistantMessage({
      message: 'Hi',
      language: 'en',
      history: [],
      include_document_context: false,
    }).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).code).toBe('assistant_unreachable')
  })
})
