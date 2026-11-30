import type { ProcessDocumentResponse } from '../../types/ocr'
import { formatBytes } from '../../utils/format'

/** Technical facts about the request and result. Shown only with "Technical details" on. */
export function ResultSummary({ response }: { response: ProcessDocumentResponse }) {
  const { uploaded_file: file, result, options } = response
  const rows: [string, string][] = [
    [
      'Uploaded file',
      `${file.filename} (${file.detected_format.toUpperCase()}, ${formatBytes(file.size_bytes)})`,
    ],
    ['Result document', result.document_name],
    ['Pages', String(result.page_count)],
    ['Goal', response.goal],
    ['Mode used', result.mode_used],
    [
      'Mode / engine sent',
      `${options.mode ?? 'service default'} / ${options.engine ?? 'service default'}`,
    ],
    ['Picture descriptions', options.describe_pictures ? 'on' : 'off'],
    ['Picture crops', options.include_crops ? 'on' : 'off'],
    ['Expert overrides', response.expert_overrides_used ? 'yes' : 'no'],
    ['Parser', [result.parser, result.parser_version].filter(Boolean).join(' · ') || '—'],
    ['Job ID', result.job_id],
  ]
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 px-4 py-3 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-slate-500">{label}</dt>
          <dd className="min-w-0 truncate text-slate-900" title={value}>
            {value}
          </dd>
        </div>
      ))}
    </dl>
  )
}
