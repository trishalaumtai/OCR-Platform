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
      className={`overflow-hidden rounded-card border-2 bg-linear-to-b from-pastel-lilac/20 via-surface to-surface shadow-soft-sm transition-colors ${
        isDragging ? 'border-apricot-mid bg-pastel-butter' : 'border-lilac-mid/50'
      }`}
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft bg-linear-to-r from-pastel-lilac/70 via-pastel-sky/40 to-transparent px-4 py-3">
        <h2 className="text-[17px] font-bold tracking-tight text-ink">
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

      <ul className="divide-y divide-line-soft" data-testid="batch-files">
        {files.map((item) => {
          const Icon = previewKind(item.file.name) === 'pdf' ? FileText : FileImage
          return (
            <li
              key={item.id}
              className="flex items-center gap-3 px-4 py-2.5 transition-colors hover:bg-pastel-sky/15"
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
                <p className="truncate text-sm font-semibold text-ink" title={item.file.name}>
                  {item.file.name}
                </p>
                <p className="text-xs text-body">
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
                    className="mt-0.5 text-xs font-semibold text-rose-ink"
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
                className="rounded-full p-1.5 text-muted hover:bg-pastel-rose hover:text-rose-ink disabled:opacity-50"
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
        className="space-y-1 border-t border-line-soft bg-linear-to-r from-cream/60 via-pastel-sky/20 to-pastel-lilac/25 px-4 py-3 text-xs text-body"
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
          <p className="font-bold text-ink" data-testid="batch-split">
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
        className="size-4 shrink-0 animate-spin text-muted"
        aria-label={t('batch.checking')}
      />
    )
  }
  return item.problem ? (
    <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-pastel-rose px-2.5 py-1 text-xs font-bold text-rose-ink ring-1 ring-rose-mid/50">
      <AlertTriangle className="size-3.5" aria-hidden /> {t('batch.status.invalid')}
    </span>
  ) : (
    <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-pastel-sage px-2.5 py-1 text-xs font-bold text-sage-ink ring-1 ring-sage-mid/50">
      <CheckCircle2 className="size-3.5" aria-hidden /> {t('batch.status.ready')}
    </span>
  )
}
