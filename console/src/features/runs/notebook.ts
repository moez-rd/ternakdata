/**
 * An executed notebook (nbformat 4), as the Output tab shows it. The notebook is the code's,
 * not the console's: an output that brings HTML or JavaScript is shown only in a frame
 * sandboxed to an origin of its own (OUTPUT_FRAME_SANDBOX), never in the console's page.
 * No React here: `bun test` checks it (notebook.test.ts).
 */

type Text = string | string[]

export type NotebookOutput = {
  output_type: 'stream' | 'display_data' | 'execute_result' | 'error' | string
  name?: string
  text?: Text
  data?: Record<string, unknown>
  ename?: string
  evalue?: string
  traceback?: string[]
}

export type NotebookCell = {
  id?: string
  cell_type: 'code' | 'markdown' | 'raw' | string
  source: Text
  metadata?: { tags?: string[]; language?: string; [key: string]: unknown }
  execution_count?: number | null
  outputs?: NotebookOutput[]
  attachments?: Record<string, Record<string, Text>>
}

export type ExecutedNotebook = { cells: NotebookCell[]; nbformat: number }

/** How one output shows. */
export type OutputView =
  | { kind: 'text'; text: string; error: boolean }
  | { kind: 'markdown'; text: string }
  | { kind: 'image'; src: string }
  | { kind: 'frame'; html: string }

/** Scripts run, in an origin of their own: no allow-same-origin, so they reach neither the
 * console's page, its storage nor its cookies, and no forms, popups or top navigation. */
export const OUTPUT_FRAME_SANDBOX = 'allow-scripts'
/** What an output frame posts to its parent: its content's height. */
export const FRAME_HEIGHT_MESSAGE = 'ternakdata:output-height'

// Terminal colours, as IPython puts them in tracebacks.
// eslint-disable-next-line no-control-regex
const ANSI = /\x1b\[[0-9;?]*[A-Za-z]/g
const IMAGES = ['image/png', 'image/jpeg', 'image/gif'] as const

export function text(value: Text | undefined): string {
  return Array.isArray(value) ? value.join('') : (value ?? '')
}

export function stripAnsi(value: string): string {
  return value.replace(ANSI, '')
}

/** The notebook, or null when `value` is not one. */
export function asNotebook(value: unknown): ExecutedNotebook | null {
  const notebook = value as ExecutedNotebook | null
  return notebook && typeof notebook === 'object' && Array.isArray(notebook.cells) ? notebook : null
}

/** Whether a cell holds the parameters the run gave, as the runner adds it. */
export function isInjectedParameters(cell: NotebookCell): boolean {
  return cell.metadata?.tags?.includes('injected-parameters') ?? false
}

/** How an output shows, by the richest of its media types the console shows; null for
 * none it knows. */
export function outputView(output: NotebookOutput): OutputView | null {
  if (output.output_type === 'stream') {
    return { kind: 'text', text: stripAnsi(text(output.text)), error: output.name === 'stderr' }
  }
  if (output.output_type === 'error') {
    const traceback = (output.traceback ?? []).map(stripAnsi).join('\n')
    return { kind: 'text', text: traceback || `${output.ename}: ${output.evalue}`, error: true }
  }
  const data = output.data ?? {}
  const media = (type: string) => (type in data ? text(data[type] as Text) : null)
  const script = media('application/javascript')
  if (script !== null) {
    return { kind: 'frame', html: `<script>${script.replace(/<\/script/gi, '<\\/script')}</script>` }
  }
  const html = media('text/html')
  if (html !== null) {
    return { kind: 'frame', html }
  }
  const markdown = media('text/markdown')
  if (markdown !== null) {
    return { kind: 'markdown', text: markdown }
  }
  const svg = media('image/svg+xml')
  if (svg !== null) {
    // As an image, an SVG runs no script.
    return { kind: 'image', src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}` }
  }
  for (const type of IMAGES) {
    const image = media(type)
    if (image !== null) {
      return { kind: 'image', src: `data:${type};base64,${image.replace(/\s/g, '')}` }
    }
  }
  const json = data['application/json']
  if (json !== undefined) {
    return { kind: 'text', text: JSON.stringify(json, null, 2), error: false }
  }
  const plain = media('text/plain')
  return plain !== null ? { kind: 'text', text: stripAnsi(plain), error: false } : null
}

/**
 * The document of an output frame: the output's HTML, then a script that posts the
 * content's height to the parent whenever it changes, which the parent takes only from
 * that frame.
 */
export function frameDocument(html: string, colors: { text: string; background: string }): string {
  return `<!doctype html>
<html><head><meta charset="utf-8">
<style>
html { color-scheme: light dark; }
body { margin: 0; padding: 4px 0; color: ${colors.text}; background: ${colors.background};
  font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; overflow-x: auto; }
table { border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { padding: 2px 8px; border-bottom: 1px solid color-mix(in srgb, currentColor 15%, transparent); text-align: right; }
th { font-weight: 600; }
</style></head><body>
${html}
<script>
(() => {
  // The body's height, not the page's, which is never less than the frame: a frame could
  // grow but never shrink. Plus the horizontal scrollbar's, when there is one.
  const root = document.documentElement;
  const height = () => document.body.getBoundingClientRect().height
    + (root.scrollWidth > root.clientWidth ? innerHeight - root.clientHeight : 0);
  const post = () => parent.postMessage({ type: ${JSON.stringify(FRAME_HEIGHT_MESSAGE)}, height: height() }, '*');
  new ResizeObserver(post).observe(document.body);
  addEventListener('load', post);
  post();
})();
</script>
</body></html>`
}
