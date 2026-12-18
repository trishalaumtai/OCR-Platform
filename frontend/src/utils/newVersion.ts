/**
 * Notices when the app on the server has been replaced by a newer build while this tab is open
 * (finding R2.1). The old tab then asks for files that no longer exist, such as the Bahasa Melayu
 * dictionary or the review page, and Vite reports it with a `vite:preloadError` event. The tab is
 * not reloaded automatically, so nothing being typed is lost: a banner asks the person to reload.
 */
type Listener = () => void

let stale = false
const listeners = new Set<Listener>()

export function markNewVersion(): void {
  if (stale) return
  stale = true
  listeners.forEach((listener) => listener())
}

export function isNewVersion(): boolean {
  return stale
}

export function subscribeNewVersion(listener: Listener): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Listens for files of this build that can no longer be downloaded. Call once at start-up. */
export function watchForNewVersion(target: Window = window): void {
  target.addEventListener('vite:preloadError', () => markNewVersion())
}

/** For tests only. */
export function resetNewVersion(): void {
  stale = false
}
