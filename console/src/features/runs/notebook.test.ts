// `bun test` in console/. What the Output tab does with an executed notebook's outputs.
import { describe, expect, test } from 'bun:test'
import { frameDocument, OUTPUT_FRAME_SANDBOX, outputView } from './notebook'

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

describe('other outputs', () => {
  test('a traceback loses its terminal colours', () => {
    const view = outputView({
      output_type: 'error',
      ename: 'ZeroDivisionError',
      evalue: 'division by zero',
      traceback: ['\u001b[31mZeroDivisionError\u001b[39m: division by zero'],
    })

    expect(view).toEqual({ kind: 'text', text: 'ZeroDivisionError: division by zero', error: true })
  })

  test('an SVG is an image, where its scripts do not run', () => {
    const view = outputView({ output_type: 'display_data', data: { 'image/svg+xml': '<svg><script>x()</script></svg>' } })

    expect(view?.kind).toBe('image')
  })

  test('a PNG is a data URI', () => {
    const view = outputView({ output_type: 'execute_result', data: { 'image/png': 'iVBO\nRw0=\n' } })

    expect(view).toEqual({ kind: 'image', src: 'data:image/png;base64,iVBORw0=' })
  })

  test('stderr is told apart from stdout', () => {
    expect(outputView({ output_type: 'stream', name: 'stderr', text: ['a', 'b'] })).toEqual({
      kind: 'text',
      text: 'ab',
      error: true,
    })
  })

  test('an output of no known type shows nothing', () => {
    expect(outputView({ output_type: 'display_data', data: { 'application/x-widget': {} } })).toBeNull()
  })
})
