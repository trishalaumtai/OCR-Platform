import { useRef, useState, type DragEvent } from 'react'

/**
 * Drag-and-drop handlers for any element. Counts enter/leave events so the highlight
 * doesn't flicker when the pointer moves over child elements.
 */
export function useFileDrop(onFiles: (files: File[]) => void, disabled = false) {
  const [isDragging, setIsDragging] = useState(false)
  const depth = useRef(0)

  const hasFiles = (event: DragEvent) => event.dataTransfer.types.includes('Files')

  const handlers = {
    onDragEnter(event: DragEvent<HTMLElement>) {
      if (!hasFiles(event)) return
      event.preventDefault()
      depth.current += 1
      if (!disabled) setIsDragging(true)
    },
    onDragOver(event: DragEvent<HTMLElement>) {
      if (!hasFiles(event)) return
      // Required for the drop event to fire; also shows the right cursor.
      event.preventDefault()
      event.dataTransfer.dropEffect = disabled ? 'none' : 'copy'
    },
    onDragLeave(event: DragEvent<HTMLElement>) {
      if (!hasFiles(event)) return
      depth.current = Math.max(depth.current - 1, 0)
      if (depth.current === 0) setIsDragging(false)
    },
    onDrop(event: DragEvent<HTMLElement>) {
      if (!hasFiles(event)) return
      event.preventDefault()
      depth.current = 0
      setIsDragging(false)
      if (!disabled) onFiles(Array.from(event.dataTransfer.files))
    },
  }

  return { isDragging: isDragging && !disabled, handlers }
}
