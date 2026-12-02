import { CloudUpload } from 'lucide-react'
import { useRef, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { useFileDrop } from '../../hooks/useFileDrop'
import { supportedFormatsLabel } from '../../utils/fileValidation'
import { SECONDARY_BUTTON } from '../common/buttonStyles'

interface FileDropzoneProps {
  acceptedExtensions: string[]
  maxUploadMb: number
  disabled?: boolean
  /** Every file dropped or chosen; the parent validates (and rejects more than one). */
  onFiles: (files: File[]) => void
}

/** Empty state of the upload workspace: drag and drop, or browse. */
export function FileDropzone({
  acceptedExtensions,
  maxUploadMb,
  disabled,
  onFiles,
}: FileDropzoneProps) {
  const { t } = useTranslation()
  const inputRef = useRef<HTMLInputElement>(null)
  const { isDragging, handlers } = useFileDrop(onFiles, disabled)

  return (
    <div
      {...handlers}
      className={`flex flex-col items-center justify-center rounded-3xl border-2 border-dashed px-6 py-12 text-center transition-colors ${
        isDragging
          ? 'border-brand-500 bg-brand-50'
          : 'border-brand-200 hover:border-brand-300 bg-white'
      }`}
    >
      <span
        className={`flex size-14 items-center justify-center rounded-full transition-colors ${
          isDragging ? 'bg-brand-100' : 'bg-brand-50'
        }`}
      >
        <CloudUpload className="text-brand-600 size-7" aria-hidden />
      </span>
      <p className="mt-4 text-base font-bold text-stone-800">
        {isDragging ? t('upload.dropzone.drop') : t('upload.dropzone.drag')}
      </p>
      <p className="mt-1 text-sm text-stone-500">{t('upload.dropzone.or')}</p>
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        className={`${SECONDARY_BUTTON} mt-3 px-5 py-2`}
      >
        {t('upload.dropzone.browse')}
      </button>
      <FileInput inputRef={inputRef} acceptedExtensions={acceptedExtensions} onFiles={onFiles} />
      <p className="mt-4 text-xs text-stone-500">
        {t('upload.dropzone.limits', {
          formats: supportedFormatsLabel(acceptedExtensions),
          max: maxUploadMb,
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
}: {
  inputRef: RefObject<HTMLInputElement | null>
  acceptedExtensions: string[]
  onFiles: (files: File[]) => void
}) {
  return (
    <input
      ref={inputRef}
      type="file"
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
