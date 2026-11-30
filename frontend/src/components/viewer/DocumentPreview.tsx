import { FileImage } from 'lucide-react'
import { useState } from 'react'
import { useObjectUrl } from '../../hooks/useObjectUrl'
import { fileExtension } from '../../utils/format'

/**
 * Basic local preview of the selected file, shown straight from the browser (nothing is uploaded).
 * PDFs use the browser's built-in viewer for now; PDF.js page rendering arrives in Week 2.
 */
export function DocumentPreview({ file }: { file: File | null }) {
  const url = useObjectUrl(file)
  const [failedUrl, setFailedUrl] = useState<string | null>(null)

  if (!file || !url) {
    return <PreviewPlaceholder message="Select a document to see a preview." />
  }

  if (fileExtension(file.name) === 'pdf') {
    return (
      <iframe
        src={url}
        title={`Preview of ${file.name}`}
        className="h-full min-h-[480px] w-full rounded-b-lg"
      />
    )
  }

  if (failedUrl === url) {
    // e.g. TIFF, which most browsers cannot display natively.
    return (
      <PreviewPlaceholder message="This browser cannot preview this image format. It can still be processed." />
    )
  }

  return (
    <div className="flex h-full min-h-[480px] items-start justify-center overflow-auto bg-slate-100 p-4">
      <img
        src={url}
        alt={`Preview of ${file.name}`}
        className="max-w-full border border-slate-200 bg-white shadow-sm"
        onError={() => setFailedUrl(url)}
      />
    </div>
  )
}

function PreviewPlaceholder({ message }: { message: string }) {
  return (
    <div className="flex h-full min-h-[480px] flex-col items-center justify-center gap-2 bg-slate-50 text-sm text-slate-500">
      <FileImage className="size-8 text-slate-300" aria-hidden />
      {message}
    </div>
  )
}
