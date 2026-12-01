import { useCallback, useEffect, useState } from 'react'

export interface ElementSize {
  width: number
  height: number
}

/**
 * Measures an element's content box and keeps it updated as the layout changes.
 * Use the returned callback as the element's `ref`.
 */
export function useElementSize<T extends HTMLElement>(): [(node: T | null) => void, ElementSize] {
  const [node, setNode] = useState<T | null>(null)
  const [size, setSize] = useState<ElementSize>({ width: 0, height: 0 })

  useEffect(() => {
    if (!node) return
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setSize((prev) => (prev.width === width && prev.height === height ? prev : { width, height }))
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [node])

  const ref = useCallback((next: T | null) => setNode(next), [])
  return [ref, size]
}
