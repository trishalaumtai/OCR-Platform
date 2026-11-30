import { CloudUpload } from 'lucide-react'
import { useRef, useState, type DragEvent } from 'react'

interface FileDropzoneProps {
  acceptedExtensions: string[]
  maxUploadMb: number
  disabled?: boolean
  onFileSelected: (file: File) => void
}

/** Drag-and-drop area with a "Browse files" fallback. Validation is left to the parent. */
export function FileDropzone({
  acceptedExtensions,
  maxUploadMb,
  disabled,
  onFileSelected,
}: FileDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [isDragging, setIsDragging] = useState(false)

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setIsDragging(false)
    if (disabled) return
    const file = event.dataTransfer.files[0]
    if (file) onFileSelected(file)
  }

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault()
        if (!disabled) setIsDragging(true)
      }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={handleDrop}
      className={`flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-12 text-center transition-colors ${
        isDragging ? 'border-blue-500 bg-blue-50' : 'border-slate-300 bg-white'
      }`}
    >
      <CloudUpload className="size-8 text-slate-400" aria-hidden />
      <p className="mt-3 text-sm font-medium text-slate-800">Drag and drop a document here</p>
      <p className="mt-1 text-sm text-slate-500">or</p>
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        className="mt-2 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 shadow-xs hover:bg-slate-50 disabled:opacity-50"
      >
        Browse files
      </button>
      <input
        ref={inputRef}
        type="file"
        className="sr-only"
        accept={acceptedExtensions.map((ext) => `.${ext}`).join(',')}
        onChange={(event) => {
          const file = event.target.files?.[0]
          if (file) onFileSelected(file)
          event.target.value = '' // allow re-selecting the same file
        }}
      />
      <p className="mt-4 text-xs text-slate-500">
        {acceptedExtensions.map((ext) => ext.toUpperCase()).join(', ')} · up to {maxUploadMb} MB
      </p>
    </div>
  )
}
