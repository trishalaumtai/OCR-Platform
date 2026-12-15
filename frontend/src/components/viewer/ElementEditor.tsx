import { Check, X } from 'lucide-react'
import { useId, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { OcrElement } from '../../types/ocr'
import { padRows, parseLatexTable, rowsToLatexTable } from '../../utils/latexTable'

interface ElementEditorProps {
  element: OcrElement
  onSave: (text: string) => void
  onCancel: () => void
}

/**
 * Inline correction of one element's text. Tables that can be read as a grid are edited cell by
 * cell (and written back in the same LaTeX form the OCR service uses); anything else is a text box.
 * Ctrl/Cmd+Enter saves, Escape cancels.
 */
export function ElementEditor({ element, onSave, onCancel }: ElementEditorProps) {
  const rows = element.type === 'Table' ? parseLatexTable(element.text) : null
  return rows ? (
    <TableEditor rows={rows} onSave={onSave} onCancel={onCancel} />
  ) : (
    <TextEditor element={element} onSave={onSave} onCancel={onCancel} />
  )
}

function shortcuts(save: () => void, cancel: () => void) {
  return (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      cancel()
    } else if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
      event.preventDefault()
      save()
    }
  }
}

function TextEditor({ element, onSave, onCancel }: ElementEditorProps) {
  const { t } = useTranslation()
  const [text, setText] = useState(element.text)
  const id = useId()
  const label = t(
    element.type === 'Formula'
      ? 'correction.formulaSource'
      : element.type === 'Table'
        ? 'correction.tableSource'
        : 'correction.correctedText',
  )
  const save = () => onSave(text)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save()
  }
  const rows = Math.min(Math.max(text.split('\n').length + 1, 2), 14)

  return (
    <form onSubmit={submit} className="space-y-2 pr-6">
      <label htmlFor={id} className="block text-xs font-bold text-body">
        {label}
      </label>
      <textarea
        id={id}
        value={text}
        rows={rows}
        autoFocus
        onChange={(e) => setText(e.target.value)}
        onKeyDown={shortcuts(save, onCancel)}
        className={`block w-full resize-y rounded-input border border-line bg-paper px-3 py-2.5 text-sm text-ink outline-none focus:border-amber focus:bg-surface focus:ring-2 focus:ring-amber/20 ${
          element.type === 'Formula' || element.type === 'Table' ? 'font-mono text-xs' : ''
        }`}
      />
      <EditorActions onCancel={onCancel} />
    </form>
  )
}

function TableEditor({
  rows: initialRows,
  onSave,
  onCancel,
}: {
  rows: string[][]
  onSave: (text: string) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const [rows, setRows] = useState(() => padRows(initialRows))
  const save = () => onSave(rowsToLatexTable(rows))
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save()
  }
  const setCell = (r: number, c: number, value: string) =>
    setRows((current) =>
      current.map((row, ri) => (ri === r ? row.map((cell, ci) => (ci === c ? value : cell)) : row)),
    )

  return (
    <form onSubmit={submit} className="space-y-2 pr-6">
      <p className="text-xs font-bold text-body">{t('correction.correctCells')}</p>
      <div className="overflow-x-auto rounded-panel border border-line">
        <table className="min-w-full border-collapse text-sm">
          <tbody>
            {rows.map((row, r) => (
              <tr key={r} className={r === 0 ? 'bg-cream' : undefined}>
                {row.map((cell, c) => (
                  <td key={c} className="border border-line-soft p-0.5">
                    <input
                      value={cell}
                      autoFocus={r === 0 && c === 0}
                      aria-label={t('correction.cell', { row: r + 1, column: c + 1 })}
                      onChange={(e) => setCell(r, c, e.target.value)}
                      onKeyDown={shortcuts(save, onCancel)}
                      className={`w-full min-w-24 rounded-[10px] bg-transparent px-2 py-1 text-ink outline-none focus:bg-surface focus:ring-2 focus:ring-amber/25 ${
                        r === 0 ? 'font-semibold' : ''
                      }`}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <EditorActions onCancel={onCancel} />
    </form>
  )
}

function EditorActions({ onCancel }: { onCancel: () => void }) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button
        type="submit"
        className="inline-flex items-center gap-1 rounded-full bg-brown-deep px-3.5 py-1.5 text-sm font-bold text-white shadow-soft-sm transition hover:bg-brown-deep/90 hover:ring-2 hover:ring-amber/40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber"
      >
        <Check className="size-3.5" aria-hidden /> {t('correction.save')}
      </button>
      <button
        type="button"
        onClick={onCancel}
        className="inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-sm font-bold text-body hover:bg-cream hover:text-ink"
      >
        <X className="size-3.5" aria-hidden /> {t('common.cancel')}
      </button>
      <span className="text-xs text-body">{t('correction.shortcuts')}</span>
    </div>
  )
}
