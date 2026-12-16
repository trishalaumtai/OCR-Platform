import { FileImage, FileText, RefreshCw, X } from 'lucide-react'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useFileDrop } from '../../hooks/useFileDrop'
import { translate } from '../../i18n/i18n'
import { describeFileType, previewKind } from '../../utils/fileValidation'
import { formatBytes } from '../../utils/format'
import { FileInput } from './FileDropzone'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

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
  const { t } = useTranslation()
  const inputRef = useRef<HTMLInputElement>(null)
  const { isDragging, handlers } = useFileDrop(onReplace, disabled)
  const Icon = previewKind(file.name) === 'pdf' ? FileText : FileImage

  return (
    <div
      {...handlers}
      className={`rounded-panel shadow-soft-sm flex items-center gap-3 border-2 px-4 py-3.5 transition-colors ${
        isDragging ? 'border-apricot-mid/60 bg-wash-butter' : 'border-peach-mid/40 bg-wash-peach'
      }`}
    >
      <span className="bg-pastel-lilac text-lilac-ink flex size-11 shrink-0 items-center justify-center rounded-[14px] ring-1 ring-white/70">
        <Icon className="size-5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-ink truncate text-sm font-bold" title={file.name}>
          {isDragging ? t('upload.file.dropToReplace') : file.name}
        </p>
        <p className="text-body text-xs">
          {translate(t, describeFileType(file.name))} · {formatBytes(file.size)}
        </p>
      </div>
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={disabled}
        className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
      >
        <RefreshCw className="size-3.5" aria-hidden /> {t('upload.file.replace')}
      </button>
      <button
        type="button"
        onClick={onRemove}
        disabled={disabled}
        className="text-muted hover:bg-pastel-rose hover:text-rose-ink rounded-full p-1.5 disabled:opacity-50"
        aria-label={t('upload.file.remove')}
        title={t('upload.file.remove')}
      >
        <X className="size-4" />
      </button>
      <FileInput inputRef={inputRef} acceptedExtensions={acceptedExtensions} onFiles={onReplace} />
    </div>
  )
}
