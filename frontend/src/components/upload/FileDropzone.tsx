import { CloudUpload } from 'lucide-react'
import { useRef, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { useFileDrop } from '../../hooks/useFileDrop'
import { supportedFormatsLabel } from '../../utils/fileValidation'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

interface FileDropzoneProps {
  acceptedExtensions: string[]
  maxUploadMb: number
  /** Most files in one batch. */
  maxFiles: number
  disabled?: boolean
  /** Every file dropped or chosen; the parent validates them (several files make a batch). */
  onFiles: (files: File[]) => void
}

/** Empty state of the upload workspace: drag and drop, or browse. */
export function FileDropzone({
  acceptedExtensions,
  maxUploadMb,
  maxFiles,
  disabled,
  onFiles,
}: FileDropzoneProps) {
  const { t } = useTranslation()
  const inputRef = useRef<HTMLInputElement>(null)
  const { isDragging, handlers } = useFileDrop(onFiles, disabled)

  return (
    <div
      {...handlers}
      className={`flex flex-col items-center justify-center rounded-card border-2 border-dashed px-6 py-12 text-center transition-colors ${
        isDragging
          ? 'border-gold bg-pastel-butter'
          : 'border-pastel-sand bg-cream/50 hover:border-gold/60 hover:bg-cream'
      }`}
    >
      <span
        className={`flex size-16 items-center justify-center rounded-full transition-colors ${
          isDragging ? 'bg-pastel-butter' : 'bg-pastel-peach'
        }`}
      >
        <CloudUpload className="size-7 text-bronze" aria-hidden />
      </span>
      <p className="mt-4 text-base font-bold text-ink">
        {isDragging ? t('upload.dropzone.drop') : t('upload.dropzone.drag')}
      </p>
      <p className="mt-1 text-sm text-body">{t('upload.dropzone.or')}</p>
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        className={`${SECONDARY_BUTTON} mt-3 px-5 py-2`}
      >
        {t('upload.dropzone.browse')}
      </button>
      <FileInput
        inputRef={inputRef}
        acceptedExtensions={acceptedExtensions}
        onFiles={onFiles}
        multiple
      />
      <p className="mt-4 text-xs text-body">
        {t('upload.dropzone.limits', {
          formats: supportedFormatsLabel(acceptedExtensions),
          max: maxUploadMb,
          files: maxFiles,
        })}
      </p>
    </div>
  )
}

/** The hidden <input type="file"> behind "Browse files" and "Replace". */
export function FileInput({
  inputRef,
  acceptedExtensions,
  onFiles,
  multiple = false,
}: {
  inputRef: RefObject<HTMLInputElement | null>
  acceptedExtensions: string[]
  onFiles: (files: File[]) => void
  /** Allow choosing several files (a batch). */
  multiple?: boolean
}) {
  return (
    <input
      ref={inputRef}
      type="file"
      multiple={multiple}
      className="sr-only"
      tabIndex={-1}
      aria-hidden
      accept={acceptedExtensions.map((ext) => `.${ext}`).join(',')}
      onChange={(event) => {
        const files = Array.from(event.target.files ?? [])
        if (files.length) onFiles(files)
        event.target.value = '' // allow choosing the same file again
      }}
    />
  )
}
