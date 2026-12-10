import {
  Bot,
  CircleAlert,
  FileText,
  FlaskConical,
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
  mock?: boolean
}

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
          document_is_simulated: Boolean(context?.text && response?.simulated),
        },
        controller.signal,
      )
      add({
        role: 'assistant',
        content: reply.reply,
        documentUsed: reply.document_context_used,
        documentTruncated: reply.document_context_truncated || Boolean(context?.truncated),
        mock: reply.mock,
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
          className="from-brand-300 to-brand-500 text-brand-950 shadow-brand-500/30 focus-visible:outline-brand-600 fixed right-4 bottom-4 z-30 inline-flex items-center gap-2 rounded-full bg-linear-to-r px-4 py-3 text-sm font-bold shadow-lg transition hover:-translate-y-px hover:shadow-xl focus-visible:outline-2 focus-visible:outline-offset-2"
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
          className="fixed inset-0 z-40 flex flex-col border-stone-200 bg-white shadow-2xl outline-none sm:top-16 sm:right-0 sm:bottom-0 sm:left-auto sm:w-[400px] sm:border-t sm:border-l"
        >
          {/* Header */}
          <header className="flex items-start gap-3 border-b border-stone-100 px-4 py-3">
            <span className="from-brand-300 to-brand-500 text-brand-950 flex size-9 shrink-0 items-center justify-center rounded-xl bg-linear-to-br">
              <Bot className="size-5" aria-hidden />
            </span>
            <div className="min-w-0 flex-1">
              <h2 className="text-[15px] font-bold text-stone-800">{t('assistant.title')}</h2>
              <StatusLine status={status} onRetry={() => void checkStatus()} />
            </div>
            <button
              type="button"
              onClick={clear}
              disabled={messages.length === 0 && !sending}
              aria-label={t('assistant.clear')}
              title={t('assistant.clear')}
              className="rounded-full p-2 text-stone-500 hover:bg-stone-100 hover:text-stone-800 focus-visible:outline-2 focus-visible:outline-stone-500 disabled:opacity-40"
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
              className="rounded-full p-2 text-stone-500 hover:bg-stone-100 hover:text-stone-800 focus-visible:outline-2 focus-visible:outline-stone-500"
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
            className="flex-1 space-y-3 overflow-y-auto bg-stone-50/60 px-4 py-4"
          >
            {messages.length === 0 && !sending && (
              <div className="space-y-3 text-sm text-stone-600">
                <p>{t('assistant.intro')}</p>
                <div className="flex flex-wrap gap-2">
                  {(['one', 'two', 'three'] as const).map((key) => (
                    <button
                      key={key}
                      type="button"
                      disabled={!ready}
                      onClick={() => {
                        setDraft(t(`assistant.examples.${key}`))
                        inputRef.current?.focus()
                      }}
                      className="border-brand-200 text-brand-800 hover:bg-brand-50 rounded-full border bg-white px-3 py-1 text-xs font-semibold disabled:opacity-50"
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
              <p className="flex items-center gap-2 text-sm text-stone-500">
                <LoaderCircle className="size-4 animate-spin" aria-hidden />
                {t('assistant.thinking')}
              </p>
            )}
          </div>

          {/* Document sharing: off by default, per result */}
          <div className="space-y-2 border-t border-stone-100 px-4 py-3 text-xs">
            {response ? (
              <>
                <label htmlFor={consentId} className="flex items-start gap-2 text-stone-700">
                  <input
                    id={consentId}
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => setConsentFor(e.target.checked ? resultKey : null)}
                    className="accent-brand-600 mt-0.5 size-3.5 shrink-0"
                  />
                  <span>
                    <span className="font-semibold">{t('assistant.consent.label')}</span>
                    <span className="mt-0.5 block text-stone-500">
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
                      <label key={value} className="flex items-center gap-1.5 text-stone-700">
                        <input
                          type="radio"
                          name="assistant-scope"
                          value={value}
                          checked={scope === value}
                          onChange={() => setScope(value)}
                          className="accent-brand-600"
                        />
                        {value === 'page'
                          ? t('assistant.consent.page', { page: reviewPage + 1 })
                          : t('assistant.consent.document')}
                      </label>
                    ))}
                  </fieldset>
                )}
                {response.simulated && (
                  <p className="flex items-center gap-1.5 rounded-lg bg-violet-50 px-2 py-1 text-violet-800">
                    <FlaskConical className="size-3.5 shrink-0" aria-hidden />
                    {t('assistant.simulatedWarning')}
                  </p>
                )}
              </>
            ) : (
              <p className="text-stone-500">{t('assistant.consent.noDocument')}</p>
            )}
          </div>

          {/* Message box */}
          <form onSubmit={submit} className="border-t border-stone-100 px-4 py-3">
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
                className="focus:border-brand-400 focus:ring-brand-200 block max-h-40 min-h-11 flex-1 resize-y rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm text-stone-800 outline-none focus:ring-2 disabled:bg-stone-50"
              />
              <button
                type="submit"
                disabled={!ready || sending || !draft.trim() || tooLong}
                className="from-brand-300 to-brand-500 text-brand-950 focus-visible:outline-brand-500 inline-flex h-11 items-center gap-1.5 rounded-full bg-linear-to-r px-4 text-sm font-bold shadow-sm focus-visible:outline-2 focus-visible:outline-offset-2 disabled:from-stone-200 disabled:to-stone-200 disabled:text-stone-500 disabled:shadow-none"
              >
                <SendHorizontal className="size-4" aria-hidden />
                <span>{t('assistant.send')}</span>
              </button>
            </div>
            {tooLong && (
              <p className="mt-1 text-xs text-red-700" role="alert">
                {t('assistant.tooLong', { max: maxMessage })}
              </p>
            )}
            <p className="mt-1.5 text-[11px] text-stone-500">{t('assistant.disclaimer')}</p>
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
  let tone = 'text-stone-500'
  if (status === 'checking') {
    text = t('assistant.status.checking')
  } else if (status === 'error' || !status.available) {
    text =
      status !== 'error' && !status.enabled
        ? t('assistant.status.disabled')
        : t('assistant.status.unavailable')
    tone = 'text-red-700'
  } else if (status.mock) {
    text = t('assistant.status.mock')
    tone = 'text-violet-800'
  } else {
    text = t('assistant.status.ready', { model: status.model ?? status.provider })
    tone = 'text-emerald-700'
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
          className="inline-flex items-center gap-1 font-semibold text-stone-600 underline-offset-2 hover:underline"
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
        className="flex gap-2 rounded-2xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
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
        className={`max-w-[85%] rounded-2xl px-3 py-2 text-sm ${
          mine
            ? 'from-brand-200 to-brand-300 text-brand-950 bg-linear-to-br'
            : 'border border-stone-200 bg-white text-stone-800'
        }`}
      >
        <p className="sr-only">{mine ? t('assistant.you') : t('assistant.assistantName')}:</p>
        <p className="break-words whitespace-pre-wrap">{message.content}</p>
        {!mine && (message.documentUsed || message.mock) && (
          <p className="mt-1.5 flex flex-wrap gap-1.5 text-[11px]">
            {message.mock && (
              <span className="rounded-full bg-violet-50 px-2 py-0.5 text-violet-800">
                {t('assistant.mockReply')}
              </span>
            )}
            {message.documentUsed && (
              <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-stone-600">
                <FileText className="size-3" aria-hidden /> {t('assistant.documentUsed')}
              </span>
            )}
          </p>
        )}
        {!mine && message.documentTruncated && (
          <p className="mt-1 text-[11px] text-orange-800">{t('assistant.documentTruncated')}</p>
        )}
      </div>
    </div>
  )
}
