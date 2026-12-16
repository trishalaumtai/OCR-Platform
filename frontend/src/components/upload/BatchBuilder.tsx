import {
  AlertTriangle,
  CheckCircle2,
  FileImage,
  FilePlus2,
  FileText,
  LoaderCircle,
  X,
} from 'lucide-react'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useFileDrop } from '../../hooks/useFileDrop'
import { translate } from '../../i18n/i18n'
import type { FieldRequest, OcrCapabilities, PictureOptions } from '../../types/ocr'
import { batchTotals, limitsOf, type BatchFile } from '../../utils/batchPlan'
import { describeFileType, previewKind } from '../../utils/fileValidation'
import { formatBytes } from '../../utils/format'
import { SECONDARY_BUTTON } from '../common/buttonStyles'
import { FileInput } from './FileDropzone'

interface BatchBuilderProps {
  files: BatchFile[]
  capabilities: OcrCapabilities
  /** Set when the batch's goal is key information: every document is read with it. */
  fieldRequest?: FieldRequest
  /** Set when the goal offers the picture options: every document is read with them. */
  pictures?: PictureOptions
  onAdd: (files: File[]) => void
  onRemove: (id: string) => void
  onClear: () => void
  disabled?: boolean
}

/**
 * Several documents processed with one goal: each file with its type, size, page count and
 * whether it can be sent, the batch totals against the limits, and Remove. More files can be
 * dropped on the list or added with "Add files".
 */
export function BatchBuilder({
  files,
  capabilities,
  fieldRequest,
  pictures,
  onAdd,
  onRemove,
  onClear,
  disabled,
}: BatchBuilderProps) {
  const { t } = useTranslation()
  const inputRef = useRef<HTMLInputElement>(null)
  const { isDragging, handlers } = useFileDrop(onAdd, disabled)
  const totals = batchTotals(files, capabilities)
  const limits = limitsOf(capabilities)

  return (
    <section
      {...handlers}
      aria-label={t('batch.listLabel')}
      className={`rounded-card bg-surface shadow-soft-sm overflow-hidden border transition-colors ${
        isDragging ? 'border-apricot-mid bg-wash-butter' : 'border-lilac-mid/40'
      }`}
    >
      <header className="border-line-soft bg-surface relative flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <span
          aria-hidden
          className="bg-lilac-mid absolute top-3 bottom-3 left-4 w-[3px] rounded-full"
        />
        <h2 className="text-ink pl-3 text-[17px] font-bold tracking-tight">
          {t('batch.title', { count: files.length })}
        </h2>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            disabled={disabled || files.length >= limits.maxFiles}
            className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
          >
            <FilePlus2 className="size-3.5" aria-hidden /> {t('batch.addFiles')}
          </button>
          <button
            type="button"
            onClick={onClear}
            disabled={disabled}
            className={`${SECONDARY_BUTTON} px-3 py-1 text-xs`}
          >
            {t('batch.clear')}
          </button>
        </div>
      </header>

      <ul className="divide-line-soft divide-y" data-testid="batch-files">
        {files.map((item) => {
          const Icon = previewKind(item.file.name) === 'pdf' ? FileText : FileImage
          return (
            <li
              key={item.id}
              className="hover:bg-wash-sky flex items-center gap-3 px-4 py-2.5 transition-colors"
              data-testid="batch-file"
            >
              <span
                className={`flex size-8 shrink-0 items-center justify-center rounded-[10px] ring-1 ${
                  previewKind(item.file.name) === 'pdf'
                    ? 'bg-pastel-sky text-sky-ink ring-sky-mid/50'
                    : 'bg-pastel-peach text-peach-ink ring-peach-mid/50'
                }`}
              >
                <Icon className="size-4" aria-hidden />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-ink truncate text-sm font-semibold" title={item.file.name}>
                  {item.file.name}
                </p>
                <p className="text-body text-xs">
                  {translate(t, describeFileType(item.file.name))} · {formatBytes(item.file.size)}
                  {item.counting
                    ? ` · ${t('batch.countingPages')}`
                    : item.pages !== null
                      ? ` · ${t('batch.pages', { count: item.pages })}`
                      : item.problem
                        ? ''
                        : ` · ${t('batch.pagesUnknown')}`}
                </p>
                {item.problem && (
                  <p
                    className="text-rose-ink mt-0.5 text-xs font-semibold"
                    data-testid="batch-file-problem"
                  >
                    {translate(t, item.problem)}
                  </p>
                )}
              </div>
              <FileStatus item={item} />
              <button
                type="button"
                onClick={() => onRemove(item.id)}
                disabled={disabled}
                className="text-muted hover:bg-pastel-rose hover:text-rose-ink rounded-full p-1.5 disabled:opacity-50"
                aria-label={t('batch.removeNamed', { name: item.file.name })}
                title={t('upload.file.remove')}
              >
                <X className="size-4" />
              </button>
            </li>
          )
        })}
      </ul>

      <footer
        className="border-line-soft bg-cream text-body space-y-1 border-t px-4 py-3 text-xs"
        data-testid="batch-totals"
      >
        <p>
          {t('batch.totals', {
            files: totals.files,
            maxFiles: limits.maxFiles,
            size: formatBytes(totals.sizeBytes),
            maxMb: limits.maxMb,
            pages: totals.pages,
            maxPages: limits.maxBatchPages,
          })}
          {totals.pagesUncertain && !totals.counting && ` · ${t('batch.someUnknown')}`}
        </p>
        {fieldRequest && (
          <p data-testid="batch-field-request">
            {t('keyInfo.batchLine', {
              category: t(`keyInfo.categories.${fieldRequest.category}`),
              count: fieldRequest.custom_fields.length,
            })}
          </p>
        )}
        {pictures && (pictures.extract_pictures || pictures.describe_pictures) && (
          <p data-testid="batch-picture-options">
            {t('upload.pictures.batchLine', {
              options: [
                pictures.extract_pictures && t('upload.pictures.extractPictures.label'),
                pictures.describe_pictures && t('upload.pictures.describePictures.label'),
              ]
                .filter(Boolean)
                .join(' · '),
            })}
          </p>
        )}
        <p>
          {t('batch.perDocument', { maxMb: capabilities.max_upload_mb, maxPages: limits.maxPages })}
        </p>
        {totals.groups.length > 1 && (
          <p className="text-ink font-bold" data-testid="batch-split">
            {t('batch.splitNote', {
              count: totals.groups.length,
              maxFiles: limits.maxFiles,
              maxMb: limits.maxMb,
              maxPages: limits.maxBatchPages,
            })}
          </p>
        )}
      </footer>
      <FileInput
        inputRef={inputRef}
        acceptedExtensions={capabilities.supported_extensions}
        onFiles={onAdd}
        multiple
      />
    </section>
  )
}

function FileStatus({ item }: { item: BatchFile }) {
  const { t } = useTranslation()
  if (item.counting) {
    return (
      <LoaderCircle
        className="text-muted size-4 shrink-0 animate-spin"
        aria-label={t('batch.checking')}
      />
    )
  }
  return item.problem ? (
    <span className="bg-pastel-rose text-rose-ink ring-rose-mid/50 inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold ring-1">
      <AlertTriangle className="size-3.5" aria-hidden /> {t('batch.status.invalid')}
    </span>
  ) : (
    <span className="bg-pastel-sage text-sage-ink ring-sage-mid/50 inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold ring-1">
      <CheckCircle2 className="size-3.5" aria-hidden /> {t('batch.status.ready')}
    </span>
  )
}
