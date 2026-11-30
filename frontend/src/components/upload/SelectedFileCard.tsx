import { FileText, X } from 'lucide-react'
import { formatBytes } from '../../utils/format'

export function SelectedFileCard({
  file,
  onRemove,
  disabled,
}: {
  file: File
  onRemove: () => void
  disabled?: boolean
}) {
  return (
    <div className="flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3">
      <FileText className="size-5 shrink-0 text-blue-600" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium" title={file.name}>
          {file.name}
        </p>
        <p className="text-xs text-slate-500">
          {formatBytes(file.size)} · {file.type || 'unknown type'}
        </p>
      </div>
      <button
        type="button"
        onClick={onRemove}
        disabled={disabled}
        className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800 disabled:opacity-50"
        aria-label="Remove file"
      >
        <X className="size-4" />
      </button>
    </div>
  )
}
