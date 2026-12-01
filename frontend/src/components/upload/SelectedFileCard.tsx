import { FileImage, FileText, RefreshCw, X } from 'lucide-react'
import { useRef } from 'react'
import { useFileDrop } from '../../hooks/useFileDrop'
import { describeFileType, previewKind } from '../../utils/fileValidation'
import { formatBytes } from '../../utils/format'
import { FileInput } from './FileDropzone'

interface SelectedFileCardProps {
  file: File
  acceptedExtensions: string[]
  onReplace: (files: File[]) => void
  onRemove: () => void
  disabled?: boolean
}

/** The chosen document: name, type and size, with Replace and Remove. A file can also be dropped on it. */
export function SelectedFileCard({
  file,
  acceptedExtensions,
  onReplace,
  onRemove,
  disabled,
}: SelectedFileCardProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const { isDragging, handlers } = useFileDrop(onReplace, disabled)
  const Icon = previewKind(file.name) === 'pdf' ? FileText : FileImage

  return (
    <div
      {...handlers}
      className={`flex items-center gap-3 rounded-lg border px-4 py-3 transition-colors ${
        isDragging ? 'border-blue-500 bg-blue-50' : 'border-slate-200 bg-white'
      }`}
    >
      <Icon className="size-5 shrink-0 text-blue-600" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium" title={file.name}>
          {isDragging ? 'Drop to replace this document' : file.name}
        </p>
        <p className="text-xs text-slate-500">
          {describeFileType(file.name)} · {formatBytes(file.size)}
        </p>
      </div>
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={disabled}
        className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
      >
        <RefreshCw className="size-3.5" aria-hidden /> Replace
      </button>
      <button
        type="button"
        onClick={onRemove}
        disabled={disabled}
        className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800 disabled:opacity-50"
        aria-label="Remove file"
        title="Remove file"
      >
        <X className="size-4" />
      </button>
      <FileInput inputRef={inputRef} acceptedExtensions={acceptedExtensions} onFiles={onReplace} />
    </div>
  )
}
