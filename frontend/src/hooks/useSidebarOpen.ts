import { useCallback, useState } from 'react'

/** localStorage key for the sidebar preference ("open" or "closed"); no document or personal data. */
export const SIDEBAR_STORAGE_KEY = 'ocr-platform.sidebar'

function storage(): Storage | undefined {
  try {
    return typeof window === 'undefined' ? undefined : window.localStorage
  } catch {
    return undefined // storage disabled (e.g. strict privacy settings): the toggle still works
  }
}

function readOpen(): boolean {
  try {
    return storage()?.getItem(SIDEBAR_STORAGE_KEY) !== 'closed'
  } catch {
    return true
  }
}

/** Whether the sidebar is shown. Open by default; the user's choice is remembered in this browser. */
export function useSidebarOpen(): [boolean, () => void] {
  const [open, setOpen] = useState(readOpen)
  const toggle = useCallback(() => {
    setOpen((current) => {
      const next = !current
      try {
        storage()?.setItem(SIDEBAR_STORAGE_KEY, next ? 'open' : 'closed')
      } catch {
        // not remembered, but the sidebar still opens and closes
      }
      return next
    })
  }, [])
  return [open, toggle]
}
