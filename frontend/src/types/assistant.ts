/** Types for the AI assistant API (mirrors backend/app/schemas/assistant.py). */
import type { Language } from '../i18n/i18n'

export type LlmMode = 'disabled' | 'mock' | 'live'

export interface AssistantStatus {
  enabled: boolean
  available: boolean
  mode: LlmMode
  provider: string
  model: string | null
  mock: boolean
  /** Error code when not available, e.g. 'assistant_unreachable'. */
  reason: string | null
  max_message_chars: number
  max_context_chars: number
  /** Where shared document text goes (never the URL): canned replies, this server, or another one. */
  model_location: 'mock' | 'platform_server' | 'other_server'
}

export interface ChatTurn {
  role: 'user' | 'assistant'
  content: string
}

/**
 * What the browser may send. There are deliberately no fields for the model, the model server,
 * credentials or the system prompt: those are backend configuration only.
 */
export interface AssistantChatRequest {
  message: string
  language: Language
  history: ChatTurn[]
  include_document_context: boolean
  document_context?: string
  document_is_simulated: boolean
}

export interface AssistantChatResponse {
  reply: string
  language: Language
  mode: LlmMode
  provider: string
  model: string | null
  mock: boolean
  document_context_used: boolean
  document_context_truncated: boolean
}
