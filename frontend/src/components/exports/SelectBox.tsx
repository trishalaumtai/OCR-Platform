import { useTranslation } from 'react-i18next'
import type { StoredDocument } from '../../types/ocr'
import { selectableForExport } from '../../utils/exportOptions'

/**
 * The checkbox that adds a document to a ZIP export. Unfinished documents get a disabled box that
 * says why (only finished documents can be exported).
 */
export function SelectBox({
  document,
  checked,
  onChange,
}: {
  document: StoredDocument
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  const { t } = useTranslation()
  const selectable = selectableForExport(document)
  return (
    <input
      type="checkbox"
      checked={selectable && checked}
      disabled={!selectable}
      onChange={(event) => onChange(event.target.checked)}
      aria-label={
        selectable
          ? t('zipExport.selectNamed', { name: document.filename })
          : t('zipExport.notSelectableNamed', { name: document.filename })
      }
      title={selectable ? undefined : t('zipExport.notSelectable')}
      className="accent-brand-600 size-4 shrink-0 cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
      data-testid="select-document"
    />
  )
}
