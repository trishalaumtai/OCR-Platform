import { useEffect, useState } from 'react'

interface ObjectUrlEntry {
  file: File
  url: string
}

/**
 * A temporary blob: URL for a local File, revoked automatically when the file changes.
 *
 * The URL is created in an effect (not useMemo) so React StrictMode's mount/unmount/mount
 * cycle in development cannot leave us holding a URL that was already revoked.
 */
export function useObjectUrl(file: File | null): string | null {
  const [entry, setEntry] = useState<ObjectUrlEntry | null>(null)

  useEffect(() => {
    if (!file) return
    const url = URL.createObjectURL(file)
    // Legitimate effect: the blob URL is an external resource that must be created and revoked in pairs.
    // oxlint-disable-next-line react/set-state-in-effect
    setEntry({ file, url })
    return () => URL.revokeObjectURL(url)
  }, [file])

  // Derived during render: a stale entry for a previous file is never returned.
  return entry && entry.file === file ? entry.url : null
}
