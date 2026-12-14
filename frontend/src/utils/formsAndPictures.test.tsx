import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { KeyInformationView } from '../components/viewer/KeyInformationView'
import { PictureOptionsPanel } from '../components/upload/PictureOptionsPanel'
import type { AiTasksApi, AssistantStatusApi } from '../hooks/useAiTasks'
import { createBatch, processDocument } from '../services/api'
import type { FieldValue, FormCheckbox, ReviewedFields } from '../types/ocr'
import { checkboxGroups, correctionsOf, withCheckbox, withFieldValues } from './fields'

const box = (id: string, extra: Partial<FormCheckbox> = {}): FormCheckbox => ({
  id,
  label: `Option ${id}`,
  group: 'Gender:',
  checked: false,
  page: 0,
  element: 2,
  evidence: `☐ Option ${id}`,
  corrected: false,
  original_checked: false,
  ...extra,
})

const userValue: FieldValue = {
  value: 'Ali',
  normalized: null,
  page: null,
  element: null,
  evidence: null,
  source: 'user',
}

const fields = (extra: Partial<ReviewedFields> = {}): ReviewedFields => ({
  category: 'application_form',
  custom_fields: [],
  extracted_at: '2026-12-14T10:00:00Z',
  method: 'rules',
  items: [
    {
      key: 'applicant_name',
      label: 'Applicant name',
      kind: 'name',
      multiple: false,
      status: 'found',
      values: [userValue],
      corrected: true,
      original_values: [],
    },
  ],
  line_items: null,
  form_fields: [
    {
      id: 'f1',
      label: 'Name',
      value: 'Ali bin Contoh',
      page: 0,
      element: 1,
      evidence: 'Name: Ali bin Contoh',
    },
  ],
  checkboxes: [
    box('c1'),
    box('c2', { checked: true, corrected: true, original_checked: false }),
    box('c3', { group: null, checked: true, original_checked: true }),
  ],
  ...extra,
})

describe('checkbox corrections', () => {
  it('keeps every existing correction, checkboxes included', () => {
    expect(correctionsOf(fields())).toEqual({
      applicant_name: { values: [userValue] },
      checkboxes: { c2: { checked: true } },
    })
    // Editing a field keeps the checkbox corrections (PUT replaces the whole map).
    expect(withFieldValues(correctionsOf(fields()), 'applicant_name', [])).toMatchObject({
      checkboxes: { c2: { checked: true } },
    })
  })

  it('ticking a box adds a correction and keeps the others', () => {
    expect(withCheckbox(fields(), box('c1'), true)).toEqual({
      applicant_name: { values: [userValue] },
      checkboxes: { c1: { checked: true }, c2: { checked: true } },
    })
  })

  it('setting a box back to what was read removes its correction', () => {
    const current = fields()
    const c2 = current.checkboxes![1]
    expect(withCheckbox(current, c2, false)).toEqual({
      applicant_name: { values: [userValue] },
    })
  })

  it('works out the original state when an older backend omits it', () => {
    const plain = box('c4', { corrected: undefined, original_checked: undefined, checked: true })
    expect(withCheckbox(fields({ checkboxes: [plain] }), plain, false).checkboxes).toEqual({
      c4: { checked: false },
    })
  })

  it('has no checkbox entry when there is nothing to keep', () => {
    expect(correctionsOf(fields({ checkboxes: null, items: [] }))).toEqual({})
  })

  it('groups boxes by their question, in reading order', () => {
    const groups = checkboxGroups([
      box('a', { group: 'Gender:' }),
      box('b', { group: 'Newsletter:' }),
      box('c', { group: 'Gender:' }),
      box('d', { group: null }),
      box('e', { group: '  ' }),
    ])
    expect(groups.map((g) => [g.group, g.boxes.map((b) => b.id)])).toEqual([
      ['Gender:', ['a', 'c']],
      ['Newsletter:', ['b']],
      [null, ['d', 'e']],
    ])
  })
})

describe('key information view: form fields and checkboxes', () => {
  const assistant: AssistantStatusApi = { status: 'checking', ready: false, recheck: () => {} }
  const aiTasks = {
    tasks: [],
    loaded: true,
    loadError: null,
    reload: () => {},
    start: async () => {
      throw new Error('not in this test')
    },
    remove: async () => {},
    decide: async () => {},
  } as unknown as AiTasksApi
  const render = (value: ReviewedFields) =>
    renderToStaticMarkup(
      <KeyInformationView
        jobId="job-1"
        fields={value}
        onFields={() => {}}
        onLocate={() => {}}
        pageCount={1}
        assistant={assistant}
        aiTasks={aiTasks}
      />,
    )

  it('shows the form fields read-only, with how to fix them', () => {
    const html = render(fields())
    expect(html).toContain('Form fields')
    expect(html).toContain('Ali bin Contoh')
    expect(html).toContain('To fix one, correct the text on the Text tab, then extract again.')
    expect(html).toContain('<th scope="col"')
    expect(html).not.toMatch(/<input[^>]*value="Ali bin Contoh"/)
  })

  it('shows each checkbox as a labelled native checkbox, its state in words, and the note', () => {
    const html = render(fields())
    expect(html).toContain('Checkboxes')
    expect(html).toContain(
      'Read from the recognised text. A tick the OCR could not read may be missing.',
    )
    expect((html.match(/type="checkbox"/g) ?? []).length).toBe(3)
    expect(html).toMatch(/<legend[^>]*>Gender:<\/legend>/)
    expect(html).toContain('Other boxes')
    expect(html).toContain('Not ticked')
    expect(html).toContain('originally Not ticked')
    expect(html).toMatch(/Corrected/)
    expect(html).toMatch(/<label[^>]*for="[^"]+"[^>]*>Option c1<\/label>/)
  })

  it('leaves both sections out when there is nothing to show (an older backend)', () => {
    const html = render(fields({ form_fields: undefined, checkboxes: undefined }))
    expect(html).not.toContain('Form fields')
    expect(html).not.toContain('Checkboxes')
  })
})

describe('picture options at upload', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('starts collapsed with both boxes unticked', () => {
    const html = renderToStaticMarkup(
      <PictureOptionsPanel
        value={{ extract_pictures: false, describe_pictures: false }}
        onChange={() => {}}
      />,
    )
    expect(html).toMatch(/^<details(?![^>]*\bopen\b)/)
    expect(html).toContain('Additional options')
    expect(html).toContain('Extract pictures and figures')
    expect(html).toContain('Describe pictures in words')
    expect(html).toContain('Slower (about 2 seconds per picture).')
    expect(html).not.toContain('checked=""')
  })

  const completed = {
    status: 'completed',
    job_id: 'job-1',
    uploaded_file: { filename: 'a.pdf' },
    result: { page_count: 1, pages: [{ elements: [] }], warnings: [] },
  }
  const stubFetch = (body: unknown) => {
    const fetchMock = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(JSON.stringify(body), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    return fetchMock
  }

  it('sends only the ticked options with an upload', async () => {
    const fetchMock = stubFetch(completed)
    const file = new File(['x'], 'a.pdf', { type: 'application/pdf' })
    await processDocument(file, {
      goal: 'editable_copy',
      pictures: { extract_pictures: true, describe_pictures: false },
    })
    let form = fetchMock.mock.calls[0][1]!.body as FormData
    expect(form.get('extract_pictures')).toBe('true')
    expect(form.has('describe_pictures')).toBe(false)

    await processDocument(file, {
      goal: 'editable_copy',
      pictures: { extract_pictures: false, describe_pictures: true },
    })
    form = fetchMock.mock.calls[1][1]!.body as FormData
    expect(form.has('extract_pictures')).toBe(false)
    expect(form.getAll('describe_pictures')).toEqual(['true'])
  })

  it('never sends describe_pictures twice when an Advanced setting is chosen too', async () => {
    const fetchMock = stubFetch(completed)
    const file = new File(['x'], 'a.pdf', { type: 'application/pdf' })
    await processDocument(file, {
      goal: 'editable_copy',
      pictures: { extract_pictures: false, describe_pictures: true },
      expert: { describe_pictures: false },
    })
    const form = fetchMock.mock.calls[0][1]!.body as FormData
    expect(form.getAll('describe_pictures')).toEqual(['false'])
  })

  it('sends them as batch body fields', async () => {
    const fetchMock = stubFetch({ batch_id: 'b1' })
    await createBatch({
      goal: 'tables',
      planned_documents: 2,
      pictures: { extract_pictures: true, describe_pictures: true },
    })
    expect(JSON.parse(fetchMock.mock.calls[0][1]!.body as string)).toEqual({
      goal: 'tables',
      planned_documents: 2,
      extract_pictures: true,
      describe_pictures: true,
    })
    await createBatch({
      goal: 'tables',
      planned_documents: 2,
      pictures: { extract_pictures: false, describe_pictures: false },
    })
    expect(JSON.parse(fetchMock.mock.calls[1][1]!.body as string)).toEqual({
      goal: 'tables',
      planned_documents: 2,
    })
  })
})
