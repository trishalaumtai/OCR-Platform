/**
 * Password-protected PDFs: the user types the password, the browser checks it with PDF.js (so the
 * preview opens), and it is sent once with the upload as `pdf_password`. The server unlocks the
 * PDF and never stores the password.
 *
 * The password lives only in the upload page's memory (`passwordReducer` state): never in the OCR
 * session, the URL, browser storage or logs. It is forgotten when the file changes or is removed,
 * and after each upload.
 */
import { previewKind } from './fileValidation'

/** Server answers that mean "this PDF needs (another) password". */
export const PDF_PASSWORD_CODES: ReadonlySet<string> = new Set([
  'pdf_password_required',
  'pdf_password_incorrect',
])

export const MAX_PDF_PASSWORD_CHARS = 1024

export function isPasswordError(code: string | null | undefined): boolean {
  return Boolean(code && PDF_PASSWORD_CODES.has(code))
}

/** pdf.js PasswordResponses.INCORRECT_PASSWORD (NEED_PASSWORD is 1). */
const PDFJS_INCORRECT_PASSWORD = 2

/** What a PDF.js failure means: a password is needed, the one given is wrong, or something else. */
export function pdfFailure(
  error: unknown,
): 'password' | 'password_incorrect' | 'damaged' | 'other' {
  const failure = error as { name?: string; code?: number } | null
  if (failure?.name === 'PasswordException') {
    return failure.code === PDFJS_INCORRECT_PASSWORD ? 'password_incorrect' : 'password'
  }
  return failure?.name === 'InvalidPDFException' ? 'damaged' : 'other'
}

/** Only PDFs ever get a password. */
export function isPdfFile(file: Pick<File, 'name' | 'type'>): boolean {
  return previewKind(file.name) === 'pdf' || file.type === 'application/pdf'
}

// ── Upload page state ─────────────────────────────────────────────────────

export interface PasswordState {
  /** The file this state is about; any other file starts again from scratch. */
  file: File | null
  /** The PDF needs a password (found by the preview, or the server said so). */
  locked: boolean
  /** The password that opened it; null until unlocked, and again after each upload. */
  password: string | null
  /** Why the field is shown again: the password did not open the PDF. */
  problem: 'incorrect' | null
}

export type PasswordAction =
  | { type: 'file'; file: File | null }
  | { type: 'locked'; file: File }
  | { type: 'unlocked'; file: File; password: string }
  | { type: 'incorrect'; file: File }
  | { type: 'uploaded' }
  | { type: 'serverError'; file: File; code: string }

export const NO_PASSWORD: PasswordState = {
  file: null,
  locked: false,
  password: null,
  problem: null,
}

export function passwordReducer(state: PasswordState, action: PasswordAction): PasswordState {
  switch (action.type) {
    case 'file':
      // A new or removed file never inherits the previous file's password.
      return action.file === state.file ? state : { ...NO_PASSWORD, file: action.file }
    case 'locked':
      if (action.file !== state.file) return { ...NO_PASSWORD, file: action.file, locked: true }
      return { ...state, locked: true }
    case 'unlocked':
      return { file: action.file, locked: true, password: action.password, problem: null }
    case 'incorrect':
      return { file: action.file, locked: true, password: null, problem: 'incorrect' }
    case 'uploaded':
      // Used once: forget it as soon as the upload has an answer.
      return state.password === null ? state : { ...state, password: null }
    case 'serverError':
      if (!isPasswordError(action.code)) return state
      return {
        file: action.file,
        locked: true,
        password: null,
        problem: action.code === 'pdf_password_incorrect' ? 'incorrect' : null,
      }
  }
}

/** The state for `file` (a state about another file counts as nothing known). */
export function passwordFor(state: PasswordState, file: File | null): PasswordState {
  return state.file === file ? state : { ...NO_PASSWORD, file }
}

/**
 * The state once the server has answered: "password required" or "incorrect" locks the file and
 * asks again, unless a new password is already held for the next try.
 */
export function withServerError(
  state: PasswordState,
  code: string | null | undefined,
): PasswordState {
  if (!state.file || !isPasswordError(code) || state.password !== null) return state
  return {
    ...state,
    locked: true,
    problem: code === 'pdf_password_incorrect' ? 'incorrect' : state.problem,
  }
}

/** Show the password field: the PDF is locked and no password is held for it. */
export function showPasswordField(state: PasswordState): boolean {
  return state.file !== null && state.locked && state.password === null
}

/** Process stays disabled until a locked PDF is unlocked. */
export function canProcessWith(state: PasswordState): boolean {
  return !state.locked || state.password !== null
}

/** The password to send with this file: only for a PDF that needed one and was unlocked. */
export function passwordToSend(state: PasswordState, file: File | null): string | undefined {
  if (!file || state.file !== file || !state.locked || !state.password) return undefined
  return isPdfFile(file) ? state.password : undefined
}
