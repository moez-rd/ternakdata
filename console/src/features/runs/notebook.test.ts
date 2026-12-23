// `bun test` in console/. What the Output tab does with an executed notebook's outputs.
import { describe, expect, test } from 'bun:test'
import {
  cellResults,
  frameDocument,
  type NotebookCell,
  notRun,
  OUTPUT_FRAME_SANDBOX,
  outputView,
  TABLE_MEDIA_TYPE,
} from './notebook'

const COLORS = { text: '#111', background: '#fff' }

describe('an output with HTML or JavaScript', () => {
  test('shows only in a sandboxed frame, as the code wrote it', () => {
    const html = '<b>rows</b><script>parent.document.title = "taken"</script>'

    const view = outputView({ output_type: 'display_data', data: { 'text/html': html, 'text/plain': 'rows' } })

    expect(view).toEqual({ kind: 'frame', html })
  })

  test('JavaScript runs in a frame too, its script left whole', () => {
    const view = outputView({
      output_type: 'display_data',
      data: { 'application/javascript': 'alert("</script><b>x</b>")' },
    })

    expect(view).toEqual({ kind: 'frame', html: '<script>alert("<\\/script><b>x</b>")</script>' })
  })

  test('the frame never shares the console’s origin', () => {
    const tokens = OUTPUT_FRAME_SANDBOX.split(' ')

    expect(tokens).not.toContain('allow-same-origin')
    expect(tokens).not.toContain('allow-top-navigation')
    expect(tokens).not.toContain('allow-popups')
    expect(tokens).not.toContain('allow-forms')
  })

  test('the frame’s document holds the output and reports its height', () => {
    const document = frameDocument('<table><tr><td>1</td></tr></table>', COLORS)

    expect(document.startsWith('<!doctype html>')).toBe(true)
    expect(document).toContain('<table><tr><td>1</td></tr></table>')
    expect(document).toContain('ternakdata:output-height')
  })
})

describe('a table', () => {
  const table = {
    columns: [{ name: 'orders', type: 'bigint' }],
    rows: [[42], [null]],
    truncated: false,
  }
  const show = (value: unknown, more: Record<string, unknown> = {}) =>
    outputView({ output_type: 'display_data', data: { [TABLE_MEDIA_TYPE]: value, ...more } })

  test('of the runner’s type shows as a grid, not its HTML', () => {
    expect(show(table, { 'text/html': '<table></table>', 'text/plain': 'orders' })).toEqual({ kind: 'table', table })
  })

  test('without rows keeps its columns', () => {
    const empty = { ...table, rows: [] }

    expect(show(empty)).toEqual({ kind: 'table', table: empty })
  })

  test('as any other HTML stays in its frame', () => {
    const view = outputView({ output_type: 'display_data', data: { 'text/html': '<table><tr><td>1</td></tr></table>' } })

    expect(view.kind).toBe('frame')
  })

  test.each([
    ['null', null],
    ['text', 'rows'],
    ['no columns', { rows: [], truncated: false }],
    ['a column without a type', { ...table, columns: [{ name: 'orders' }] }],
    ['an empty column', { ...table, columns: [null] }],
    ['rows that are not lists', { ...table, rows: [{ orders: 1 }] }],
    ['a row of another length', { ...table, rows: [[1, 2]] }],
    ['no word on more rows', { columns: table.columns, rows: table.rows }],
  ])('of a wrong shape is not supported: %s', (_, value) => {
    expect(show(value)).toEqual({ kind: 'unsupported', type: TABLE_MEDIA_TYPE })
    expect(show(value, { 'text/plain': 'orders' })).toEqual({ kind: 'value', text: 'orders', code: false })
  })
})

describe('an error', () => {
  test('has its name and message apart from the traceback, where the failed line is marked', () => {
    const view = outputView({
      output_type: 'error',
      ename: 'ZeroDivisionError',
      evalue: 'division by zero',
      traceback: [
        '\u001b[31mZeroDivisionError\u001b[39m   Traceback (most recent call last)',
        'Cell \u001b[32mIn[2]\u001b[39m, line 2\n      1 day = 1\n\u001b[32m----> 2\u001b[39m day / 0',
        'ZeroDivisionError: division by zero',
      ],
    })

    expect(view).toEqual({
      kind: 'error',
      name: 'ZeroDivisionError',
      message: 'division by zero',
      traceback: [
        { text: 'ZeroDivisionError   Traceback (most recent call last)', failed: false },
        { text: 'Cell In[2], line 2', failed: false },
        { text: '      1 day = 1', failed: false },
        { text: '----> 2 day / 0', failed: true },
        { text: 'ZeroDivisionError: division by zero', failed: false },
      ],
    })
  })

  test('with a long message is cut, when the traceback has the whole of it', () => {
    const evalue = Array.from({ length: 40 }, (_, index) => `line ${index + 1}`).join('\n')

    const cut = outputView({ output_type: 'error', ename: 'E', evalue, traceback: [`E: ${evalue}`] })
    const whole = outputView({ output_type: 'error', ename: 'E', evalue })

    expect(cut).toMatchObject({ message: 'line 1\nline 2\nline 3\nline 4\nline 5\nline 6\n…' })
    expect(whole).toMatchObject({ message: evalue, traceback: [] })
  })
})

describe('text', () => {
  test('on stderr is told apart from a printout', () => {
    expect(outputView({ output_type: 'stream', name: 'stdout', text: 'a\n' })).toEqual({ kind: 'printout', text: 'a' })
    expect(outputView({ output_type: 'stream', name: 'stderr', text: ['a', 'b'] })).toEqual({ kind: 'stderr', text: 'ab' })
  })

  test('of a progress bar is what it wrote last', () => {
    const view = outputView({ output_type: 'stream', name: 'stderr', text: ' 10%\r 50%\r100%\r\nready\r\n' })

    expect(view).toEqual({ kind: 'stderr', text: '100%\nready' })
  })

  test('of a dict or JSON reads as code, and of a number does not', () => {
    const value = (data: Record<string, unknown>) => outputView({ output_type: 'execute_result', data })

    expect(value({ 'text/plain': "{'orders': 59}" })).toEqual({ kind: 'value', text: "{'orders': 59}", code: true })
    expect(value({ 'text/plain': '1284' })).toEqual({ kind: 'value', text: '1284', code: false })
    expect(value({ 'application/json': { a: 1 } })).toEqual({ kind: 'value', text: '{\n  "a": 1\n}', code: true })
  })
})

describe('images and what is not supported', () => {
  test('an SVG is an image, where its scripts do not run', () => {
    const view = outputView({ output_type: 'display_data', data: { 'image/svg+xml': '<svg><script>x()</script></svg>' } })

    expect(view.kind).toBe('image')
  })

  test('a PNG is a data URI', () => {
    const view = outputView({ output_type: 'execute_result', data: { 'image/png': 'iVBO\nRw0=\n' } })

    expect(view).toEqual({ kind: 'image', src: 'data:image/png;base64,iVBORw0=' })
  })

  test('an unknown type is named, unless there is plain text to show', () => {
    const data = { 'application/geo+json': {} }

    expect(outputView({ output_type: 'display_data', data })).toEqual({
      kind: 'unsupported',
      type: 'application/geo+json',
    })
    expect(outputView({ output_type: 'display_data', data: { ...data, 'text/plain': '<Map>' } })).toEqual({
      kind: 'value',
      text: '<Map>',
      code: false,
    })
  })
})

describe('the results of a cell', () => {
  const cell = (more: Partial<NotebookCell>): NotebookCell => ({
    cell_type: 'code',
    source: 'x',
    execution_count: 1,
    outputs: [],
    ...more,
  })
  const SQL = { language: 'sql' }

  test('keep their order, with what is printed in pieces as one printout', () => {
    const results = cellResults(
      cell({
        outputs: [
          { output_type: 'stream', name: 'stdout', text: 'a\n' },
          { output_type: 'stream', name: 'stdout', text: 'b\n' },
          { output_type: 'stream', name: 'stderr', text: 'careful\n' },
          { output_type: 'execute_result', data: { 'text/plain': '1' } },
          { output_type: 'stream', name: 'stdout', text: '\n' },
        ],
      }),
    )

    expect(results).toEqual([
      { kind: 'printout', text: 'a\nb' },
      { kind: 'stderr', text: 'careful' },
      { kind: 'value', text: '1', code: false },
    ])
  })

  test('of a SQL statement that returns no columns say how long it took', () => {
    const execution = {
      'iopub.execute_input': '2026-12-19T07:00:00.000000Z',
      'shell.execute_reply': '2026-12-19T07:00:02.400000Z',
    }

    expect(cellResults(cell({ metadata: { ...SQL, execution } }))).toEqual([{ kind: 'done', seconds: 2.4 }])
    expect(cellResults(cell({ metadata: SQL }))).toEqual([{ kind: 'done', seconds: null }])
  })

  test('of other cells without outputs are none', () => {
    const failed = { output_type: 'error', ename: 'E', evalue: 'x' }

    expect(cellResults(cell({}))).toEqual([])
    expect(cellResults(cell({ metadata: SQL, execution_count: null }))).toEqual([])
    expect(cellResults(cell({ metadata: SQL, outputs: [failed] })).map((view) => view.kind)).toEqual(['error'])
  })

  test('a code cell without a number did not run, unless it is empty', () => {
    expect(notRun(cell({ execution_count: null }))).toBe(true)
    expect(notRun(cell({}))).toBe(false)
    expect(notRun(cell({ execution_count: null, source: ' ' }))).toBe(false)
    expect(notRun(cell({ execution_count: null, cell_type: 'markdown' }))).toBe(false)
  })
})
