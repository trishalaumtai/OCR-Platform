import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  getCurrentUser,
  getUsage,
  SIGNED_OUT_EVENT,
  signIn as apiSignIn,
  signOut as apiSignOut,
} from '../services/api'
import type { AccountUsage, CurrentUser } from '../types/ocr'
import { AuthContext, type Auth, type AuthStatus, type SignedOutReason } from './authContext'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [user, setUser] = useState<CurrentUser | null>(null)
  const [reason, setReason] = useState<SignedOutReason>(null)
  const [usage, setUsage] = useState<AccountUsage | null>(null)
  const [attempt, setAttempt] = useState(0)
  const statusRef = useRef(status)
  useEffect(() => {
    statusRef.current = status
  })

  // Is there a session already (e.g. after a reload)?
  useEffect(() => {
    const controller = new AbortController()
    getCurrentUser(controller.signal).then(
      (current) => {
        setUser(current)
        setStatus(current ? 'signedIn' : 'signedOut')
        if (current) setReason(null)
      },
      () => {
        if (controller.signal.aborted) return
        setStatus('signedOut')
        setReason('unreachable')
      },
    )
    return () => controller.abort()
  }, [attempt])

  // Any request that finds the session gone (expired, ended, account disabled) signs the page out.
  useEffect(() => {
    const onSignedOut = (event: Event) => {
      const code = (event as CustomEvent<string>).detail
      if (statusRef.current === 'signedIn') {
        setReason(code === 'account_disabled' ? 'disabled' : 'expired')
      }
      setStatus('signedOut')
      setUser(null)
      setUsage(null)
    }
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut)
  }, [])

  const refreshUsage = useCallback(() => {
    getUsage().then(setUsage, () => undefined)
  }, [])
  useEffect(() => {
    if (status === 'signedIn') refreshUsage()
  }, [status, refreshUsage])

  const signIn = useCallback(async (username: string, password: string) => {
    const current = await apiSignIn(username, password)
    setUser(current)
    setReason(null)
    setStatus('signedIn')
  }, [])

  const signOut = useCallback(async () => {
    await apiSignOut().catch(() => undefined) // signed out locally even if the backend is unreachable
    setUser(null)
    setUsage(null)
    setReason(null)
    setStatus('signedOut')
  }, [])

  const retry = useCallback(() => {
    setStatus('loading')
    setAttempt((n) => n + 1)
  }, [])

  const value = useMemo<Auth>(
    () => ({ status, user, reason, usage, refreshUsage, signIn, signOut, retry }),
    [status, user, reason, usage, refreshUsage, signIn, signOut, retry],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
