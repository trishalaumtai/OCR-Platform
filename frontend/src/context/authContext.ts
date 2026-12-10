import { createContext, useContext } from 'react'
import type { AccountUsage, CurrentUser } from '../types/ocr'

/**
 * Who is signed in, and today's usage. Accounts are created by an administrator; the session is an
 * HttpOnly cookie the page cannot read, so the backend is asked (`GET /api/auth/me`).
 *
 *   loading --> signedIn <--> signedOut   (signedOut also after the session expires or is ended)
 */
export type AuthStatus = 'loading' | 'signedIn' | 'signedOut'

/** Why the user is looking at the sign-in page (null: they have not signed in yet). */
export type SignedOutReason = 'expired' | 'disabled' | 'unreachable' | null

export interface Auth {
  status: AuthStatus
  user: CurrentUser | null
  reason: SignedOutReason
  /** Today's pages and active jobs; null until loaded (or if it could not be loaded). */
  usage: AccountUsage | null
  refreshUsage: () => void
  /** Rejects with the ApiError (login_failed, login_rate_limited, account_disabled, ...). */
  signIn: (username: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  /** Ask the backend again (after "backend not reachable"). */
  retry: () => void
}

export const AuthContext = createContext<Auth | null>(null)

export function useAuth(): Auth {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth must be used inside <AuthProvider>')
  return auth
}
