import { useTranslation } from 'react-i18next'
import type { ProcessDocumentResponse } from '../../types/ocr'
import { formatBytes } from '../../utils/format'

/** Technical facts about the request and result. Shown only with "Technical details" on. */
export function ResultSummary({ response }: { response: ProcessDocumentResponse }) {
  const { t } = useTranslation()
  const { uploaded_file: file, result, options } = response
  const label = (key: string) => t(`review.summary.${key}`)
  const onOff = (value: boolean) => (value ? t('common.on') : t('common.off'))
  const serviceDefault = label('serviceDefault')
  // Values are technical identifiers (formats, modes, IDs) and stay as they are.
  const rows: [string, string][] = [
    [
      label('uploadedFile'),
      `${file.filename} (${file.detected_format.toUpperCase()}, ${formatBytes(file.size_bytes)})`,
    ],
    [label('resultDocument'), result.document_name],
    [label('pages'), String(result.page_count)],
    [label('goal'), response.goal],
    [label('modeUsed'), result.mode_used],
    [
      label('modeEngineSent'),
      `${options.mode ?? serviceDefault} / ${options.engine ?? serviceDefault}`,
    ],
    [label('pictureDescriptions'), onOff(options.describe_pictures)],
    [label('pictureCrops'), onOff(options.include_crops)],
    [label('expertOverrides'), response.expert_overrides_used ? t('common.yes') : t('common.no')],
    [label('parser'), [result.parser, result.parser_version].filter(Boolean).join(' · ') || '—'],
    [label('jobId'), result.job_id],
  ]
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 px-4 py-3 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted">{label}</dt>
          <dd className="min-w-0 truncate font-semibold text-ink" title={value}>
            {value}
          </dd>
        </div>
      ))}
    </dl>
  )
}
