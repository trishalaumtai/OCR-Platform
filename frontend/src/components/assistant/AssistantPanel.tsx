import {
  Bot,
  CircleAlert,
  FileText,
  LoaderCircle,
  RefreshCw,
  SendHorizontal,
  Trash2,
  X,
} from 'lucide-react'
import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useOcrSession } from '../../context/ocrSessionContext'
import { currentLanguage, errorText } from '../../i18n/i18n'
import { ApiError, getAssistantStatus, sendAssistantMessage } from '../../services/api'
import type { AssistantStatus, ChatTurn } from '../../types/assistant'
import { buildDocumentContext, type ContextScope } from '../../utils/assistantContext'
import { applyEdits } from '../../utils/edits'

interface ChatMessage {
  id: number
  role: 'user' | 'assistant' | 'error'
  /** The text typed or received. For errors, the backend's English message (the fallback). */
  content: string
  /** Errors: the stable code, so the message is translated when shown (and follows language changes). */
  code?: string
  /** Assistant replies: what went into the answer. */
  documentUsed?: boolean
  documentTruncated?: boolean
}

/** One pastel per starter suggestion, so the intro area is colourful, not a row of grey pills. */
const EXAMPLE_TONES = [
  'border-peach-mid/60 bg-pastel-peach/60 text-peach-ink hover:bg-pastel-peach',
  'border-sky-mid/60 bg-pastel-sky/60 text-sky-ink hover:bg-pastel-sky',
  'border-lilac-mid/60 bg-pastel-lilac/60 text-lilac-ink hover:bg-pastel-lilac',
]

/** Turns sent back as context; the backend trims further to LLM_MAX_HISTORY_MESSAGES. */
const MAX_HISTORY = 12
const FALLBACK_MAX_MESSAGE = 2000
const FALLBACK_MAX_CONTEXT = 12000

/**
 * The AI assistant: a launcher button and a side panel (a full-screen sheet on phones).
 *
 * Privacy: the conversation lives in this component's memory only and is gone after a refresh.
 * Nothing about the document is sent unless the user ticks the consent box, which starts off for
 * every new result; then only the reviewed text of the chosen scope is sent, never the file.
 * Replies are shown as plain text (React escapes it), never as HTML, and links are not clickable.
 */
export function AssistantPanel() {
  const { t } = useTranslation()
  const { response, edits, reviewPage } = useOcrSession()
  const [open, setOpen] = useState(false)
  const [status, setStatus] = useState<AssistantStatus | 'checking' | 'error'>('checking')
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  // Consent belongs to one result: a new document always starts with sharing off.
  const resultKey = response ? `${response.result.job_id}|${response.uploaded_file.filename}` : null
  const [consentFor, setConsentFor] = useState<string | null>(null)
  const [scope, setScope] = useState<ContextScope>('page')
  const consent = resultKey !== null && consentFor === resultKey

  const launcherRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const logRef = useRef<HTMLDivElement>(null)
  const nextId = useRef(1)
  const inFlight = useRef<AbortController | null>(null)
  const inputId = useId()
  const consentId = useId()

  // Availability is checked each time the panel opens (and on "Check again").
  const statusRequest = useRef<AbortController | null>(null)
  const checkStatus = useCallback(async () => {
    statusRequest.current?.abort()
    const controller = new AbortController()
    statusRequest.current = controller
    setStatus('checking')
    try {
      setStatus(await getAssistantStatus(controller.signal))
    } catch {
      if (!controller.signal.aborted) setStatus('error')
    }
  }, [])
  const openPanel = () => {
    setOpen(true)
    void checkStatus()
  }

  // Give focus back to the launcher on close (focus on open is handled below, once ready is known).
  const close = useCallback(() => {
    setOpen(false)
    window.setTimeout(() => launcherRef.current?.focus(), 0)
  }, [])

  // Keep the newest message in view.
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight })
  }, [messages, sending])

  // Abort a pending request if the app unmounts.
  useEffect(
    () => () => {
      inFlight.current?.abort()
      statusRequest.current?.abort()
    },
    [],
  )

  const ready = typeof status === 'object' && status.enabled && status.available
  const maxMessage = typeof status === 'object' ? status.max_message_chars : FALLBACK_MAX_MESSAGE
  const maxContext = typeof status === 'object' ? status.max_context_chars : FALLBACK_MAX_CONTEXT
  const tooLong = draft.trim().length > maxMessage

  // On open, focus moves into the panel straight away; once the assistant is ready (the message
  // box is disabled until then) it moves to the message box.
  useEffect(() => {
    if (!open) return
    if (ready) inputRef.current?.focus()
    else if (!panelRef.current?.contains(document.activeElement)) panelRef.current?.focus()
  }, [open, ready])

  const reviewed = useMemo(
    () => (response ? applyEdits(response.result, edits) : null),
    [response, edits],
  )

  function add(message: Omit<ChatMessage, 'id'>) {
    setMessages((current) => [...current, { ...message, id: nextId.current++ }])
  }

  async function send(text: string) {
    const message = text.trim()
    if (!message || sending || !ready || message.length > maxMessage) return

    const history: ChatTurn[] = messages
      .filter((m): m is ChatMessage & { role: 'user' | 'assistant' } => m.role !== 'error')
      .slice(-MAX_HISTORY)
      .map(({ role, content }) => ({ role, content }))

    const context =
      consent && reviewed ? buildDocumentContext(reviewed, scope, reviewPage, maxContext) : null

    add({ role: 'user', content: message })
    setDraft('')
    setSending(true)
    const controller = new AbortController()
    inFlight.current = controller
    try {
      const reply = await sendAssistantMessage(
        {
          message,
          language: currentLanguage(),
          history,
          include_document_context: Boolean(context?.text),
          ...(context?.text ? { document_context: context.text } : {}),
        },
        controller.signal,
      )
      add({
        role: 'assistant',
        content: reply.reply,
        documentUsed: reply.document_context_used,
        documentTruncated: reply.document_context_truncated || Boolean(context?.truncated),
      })
    } catch (error) {
      if (controller.signal.aborted && !(error instanceof ApiError)) return
      const apiError =
        error instanceof ApiError
          ? error
          : new ApiError(0, 'unexpected', 'Something went wrong. Please try again.')
      add({ role: 'error', code: apiError.code, content: apiError.message })
      // The model may have gone away: refresh the status line.
      if (apiError.code.startsWith('assistant_') || apiError.code === 'network_error') {
        void checkStatus()
      }
    } finally {
      if (inFlight.current === controller) inFlight.current = null
      setSending(false)
      inputRef.current?.focus()
    }
  }

  function clear() {
    inFlight.current?.abort()
    inFlight.current = null
    setSending(false)
    setMessages([])
    inputRef.current?.focus()
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void send(draft)
  }

  return (
    <>
      {!open && (
        <button
          ref={launcherRef}
          type="button"
          onClick={openPanel}
          aria-expanded={false}
          aria-controls="assistant-panel"
          aria-label={t('assistant.open')}
          className="fixed right-4 bottom-4 z-30 inline-flex items-center gap-2 rounded-full bg-linear-to-r from-gold-light to-bronze-light px-4 py-3 text-sm font-bold text-ink shadow-soft ring-1 ring-white/50 transition hover:-translate-y-px hover:shadow-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze"
        >
          <Bot className="size-5" aria-hidden />
          <span className="hidden sm:inline">{t('assistant.title')}</span>
        </button>
      )}

      {open && (
        <aside
          ref={panelRef}
          id="assistant-panel"
          tabIndex={-1}
          aria-label={t('assistant.title')}
          onKeyDown={(event) => {
            if (event.key === 'Escape') close()
          }}
          // Phones: a full-screen sheet. Larger screens: a side panel below the header, so the
          // language switch and backend status stay usable while it is open.
          className="fixed inset-0 z-40 flex flex-col border-line bg-paper shadow-soft outline-none sm:top-16 sm:right-0 sm:bottom-0 sm:left-auto sm:w-[400px] sm:border-t sm:border-l"
        >
          {/* Header */}
          <header className="flex items-start gap-3 border-b border-peach-mid/30 bg-linear-to-r from-pastel-peach/25 via-surface to-pastel-lilac/15 px-4 py-3">
            <span className="hero-wash flex size-10 shrink-0 items-center justify-center rounded-[14px] text-bronze ring-1 ring-white/80">
              <Bot className="size-5" aria-hidden />
            </span>
            <div className="min-w-0 flex-1">
              <h2 className="text-[17px] font-bold tracking-tight text-ink">{t('assistant.title')}</h2>
              <StatusLine status={status} onRetry={() => void checkStatus()} />
            </div>
            <button
              type="button"
              onClick={clear}
              disabled={messages.length === 0 && !sending}
              aria-label={t('assistant.clear')}
              title={t('assistant.clear')}
              className="rounded-full p-2 text-muted hover:bg-pastel-rose hover:text-rose-ink focus-visible:outline-2 focus-visible:outline-bronze disabled:opacity-40"
            >
              <Trash2 className="size-4" />
            </button>
            <button
              type="button"
              onClick={close}
              aria-expanded
              aria-controls="assistant-panel"
              aria-label={t('assistant.close')}
              title={t('assistant.close')}
              className="rounded-full p-2 text-muted hover:bg-pastel-sky hover:text-sky-ink focus-visible:outline-2 focus-visible:outline-bronze"
            >
              <X className="size-4" />
            </button>
          </header>

          {/* Conversation */}
          <div
            ref={logRef}
            role="log"
            aria-label={t('assistant.messagesLabel')}
            aria-live="polite"
            className="flex-1 space-y-3 overflow-y-auto bg-linear-to-b from-cream/60 via-cream/40 to-pastel-sky/20 px-4 py-4"
          >
            {messages.length === 0 && !sending && (
              <div className="space-y-3 text-sm text-body">
                <p>{t('assistant.intro')}</p>
                <div className="flex flex-wrap gap-2">
                  {(['one', 'two', 'three'] as const).map((key, index) => (
                    <button
                      key={key}
                      type="button"
                      disabled={!ready}
                      onClick={() => {
                        setDraft(t(`assistant.examples.${key}`))
                        inputRef.current?.focus()
                      }}
                      className={`rounded-full border px-3 py-1.5 text-xs font-bold shadow-soft-sm disabled:opacity-50 ${EXAMPLE_TONES[index]}`}
                    >
                      {t(`assistant.examples.${key}`)}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((message) => (
              <MessageBubble key={message.id} message={message} />
            ))}
            {sending && (
              <p className="flex items-center gap-2 text-sm text-body">
                <LoaderCircle className="size-4 animate-spin" aria-hidden />
                {t('assistant.thinking')}
              </p>
            )}
          </div>

          {/* Document sharing: off by default, per result */}
          <div className="space-y-2 border-t border-line px-4 py-3 text-xs">
            {response ? (
              <>
                <label htmlFor={consentId} className="flex items-start gap-2 text-body">
                  <input
                    id={consentId}
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => setConsentFor(e.target.checked ? resultKey : null)}
                    className="accent-bronze mt-0.5 size-3.5 shrink-0"
                  />
                  <span>
                    <span className="font-semibold">{t('assistant.consent.label')}</span>
                    <span className="mt-0.5 block text-muted">
                      {t('assistant.consent.hint')}
                      {typeof status === 'object' &&
                        ` ${t(`assistant.consent.where.${status.model_location}`)}`}
                    </span>
                  </span>
                </label>
                {consent && (
                  <fieldset className="flex flex-wrap gap-x-4 gap-y-1 pl-5.5">
                    <legend className="sr-only">{t('assistant.consent.scopeLabel')}</legend>
                    {(['page', 'document'] as const).map((value) => (
                      <label key={value} className="flex items-center gap-1.5 text-body">
                        <input
                          type="radio"
                          name="assistant-scope"
                          value={value}
                          checked={scope === value}
                          onChange={() => setScope(value)}
                          className="accent-bronze"
                        />
                        {value === 'page'
                          ? t('assistant.consent.page', { page: reviewPage + 1 })
                          : t('assistant.consent.document')}
                      </label>
                    ))}
                  </fieldset>
                )}
              </>
            ) : (
              <p className="text-muted">{t('assistant.consent.noDocument')}</p>
            )}
          </div>

          {/* Message box */}
          <form onSubmit={submit} className="border-t border-line px-4 py-3">
            <label htmlFor={inputId} className="sr-only">
              {t('assistant.inputLabel')}
            </label>
            <div className="flex items-end gap-2">
              <textarea
                ref={inputRef}
                id={inputId}
                value={draft}
                rows={2}
                disabled={!ready}
                placeholder={t('assistant.placeholder')}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(event) => {
                  // Enter sends; Shift+Enter adds a new line.
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    void send(draft)
                  }
                }}
                aria-invalid={tooLong}
                className="block max-h-40 min-h-11 flex-1 resize-y rounded-input border border-line bg-surface px-3.5 py-2.5 text-sm text-ink outline-none placeholder:text-muted focus:border-bronze focus:ring-2 focus:ring-bronze/20 disabled:bg-cream disabled:text-muted"
              />
              <button
                type="submit"
                disabled={!ready || sending || !draft.trim() || tooLong}
                className="inline-flex h-11 items-center gap-1.5 rounded-full bg-linear-to-r from-gold-light to-bronze-light px-4 text-sm font-bold text-ink shadow-soft-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze disabled:from-line disabled:to-line disabled:text-muted disabled:shadow-none"
              >
                <SendHorizontal className="size-4" aria-hidden />
                <span>{t('assistant.send')}</span>
              </button>
            </div>
            {tooLong && (
              <p className="mt-1 text-xs font-bold text-rose-ink" role="alert">
                {t('assistant.tooLong', { max: maxMessage })}
              </p>
            )}
            <p className="mt-1.5 text-[11px] text-body">{t('assistant.disclaimer')}</p>
          </form>
        </aside>
      )}
    </>
  )
}

function StatusLine({
  status,
  onRetry,
}: {
  status: AssistantStatus | 'checking' | 'error'
  onRetry: () => void
}) {
  const { t } = useTranslation()
  let text: string
  let tone = 'text-body'
  if (status === 'checking') {
    text = t('assistant.status.checking')
  } else if (status === 'error' || !status.available) {
    text =
      status !== 'error' && !status.enabled
        ? t('assistant.status.disabled')
        : t('assistant.status.unavailable')
    tone = 'text-rose-ink'
  } else {
    text = t('assistant.status.ready', { model: status.model ?? status.provider })
    tone = 'text-sage-ink'
  }
  const canRetry =
    status === 'error' || (status !== 'checking' && status.enabled && !status.available)
  return (
    <p className={`flex flex-wrap items-center gap-x-2 text-xs ${tone}`} role="status">
      {text}
      {canRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1 font-bold text-bronze underline-offset-2 hover:underline"
        >
          <RefreshCw className="size-3" aria-hidden /> {t('assistant.retryStatus')}
        </button>
      )}
    </p>
  )
}

/** One message. Text only: model output is never rendered as HTML or Markdown. */
function MessageBubble({ message }: { message: ChatMessage }) {
  const { t, i18n } = useTranslation()
  if (message.role === 'error') {
    return (
      <div
        role="alert"
        className="flex gap-2 rounded-panel border border-rose-mid/60 bg-pastel-rose px-3.5 py-2.5 text-sm text-rose-ink"
      >
        <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
        <p className="break-words whitespace-pre-wrap">
          {errorText(t, i18n.language, {
            code: message.code ?? 'unexpected',
            message: message.content,
          })}
        </p>
      </div>
    )
  }
  const mine = message.role === 'user'
  return (
    <div className={`flex ${mine ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`max-w-[85%] rounded-panel px-3.5 py-2.5 text-sm ${
          mine
            ? 'bg-pastel-sky text-sky-ink ring-1 ring-sky-mid/40'
            : 'border border-lilac-mid/40 bg-surface text-body'
        }`}
      >
        <p className="sr-only">{mine ? t('assistant.you') : t('assistant.assistantName')}:</p>
        <p className="break-words whitespace-pre-wrap">{message.content}</p>
        {!mine && message.documentUsed && (
          <p className="mt-1.5 flex flex-wrap gap-1.5 text-[11px]">
            <span className="inline-flex items-center gap-1 rounded-full bg-pastel-sage px-2 py-0.5 text-sage-ink ring-1 ring-sage-mid/40">
              <FileText className="size-3" aria-hidden /> {t('assistant.documentUsed')}
            </span>
          </p>
        )}
        {!mine && message.documentTruncated && (
          <p className="mt-1 text-[11px] font-semibold text-butter-ink">{t('assistant.documentTruncated')}</p>
        )}
      </div>
    </div>
  )
}
