/**
 * Copies text to the clipboard. `navigator.clipboard` exists only in secure contexts (HTTPS or
 * localhost); on the plain-HTTP tailnet site it is undefined, so the copy buttons did nothing.
 * Falls back to a hidden textarea and `document.execCommand('copy')`, which works there.
 * Resolves true when the text was copied.
 */
export async function copyText(text: string): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // blocked: try the fallback
    }
  }
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  const focused = document.activeElement as HTMLElement | null
  area.select()
  try {
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    area.remove()
    focused?.focus()
  }
}
