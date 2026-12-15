import { CloudUpload } from 'lucide-react'
import { useRef, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { useFileDrop } from '../../hooks/useFileDrop'
import { supportedFormatsLabel } from '../../utils/fileValidation'
import { PASTEL_BUTTON } from '../common/buttonStyles'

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
      className={`relative flex flex-col items-center justify-center overflow-hidden rounded-card border-2 border-dashed px-6 py-12 text-center transition-colors ${
        isDragging
          ? 'border-apricot-mid bg-pastel-butter'
          : 'dropzone-wash border-peach-mid/60 hover:border-rose-mid/70'
      }`}
    >
      {!isDragging && (
        <>
          <span
            aria-hidden
            className="pointer-events-none absolute -top-16 -right-12 size-48 rounded-full bg-pastel-sky/40"
          />
          <span
            aria-hidden
            className="pointer-events-none absolute -bottom-20 -left-14 size-44 rounded-full bg-pastel-lilac/35"
          />
          <span
            aria-hidden
            className="pointer-events-none absolute top-8 left-10 size-2 rounded-full bg-peach-mid/70"
          />
        </>
      )}
      <span
        className={`relative flex size-16 items-center justify-center rounded-full shadow-soft-sm ring-1 ring-white/80 transition-colors ${
          isDragging
            ? 'bg-pastel-butter text-butter-ink'
            : 'bg-linear-to-br from-pastel-peach via-pastel-rose to-pastel-lilac text-peach-ink'
        }`}
      >
        <CloudUpload className="size-7" aria-hidden />
      </span>
      <p className="mt-4 text-base font-bold text-ink">
        {isDragging ? t('upload.dropzone.drop') : t('upload.dropzone.drag')}
      </p>
      <p className="mt-1 text-sm text-body">{t('upload.dropzone.or')}</p>
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        className={`${PASTEL_BUTTON} mt-3 px-5 py-2`}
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
