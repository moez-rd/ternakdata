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
  metadata?: {
    tags?: string[]
    language?: string
    /** When the runner sent the cell and had its answer, as nbclient records it. */
    execution?: Record<string, string>
    [key: string]: unknown
  }
  execution_count?: number | null
  outputs?: NotebookOutput[]
  attachments?: Record<string, Record<string, Text>>
}

export type ExecutedNotebook = { cells: NotebookCell[]; nbformat: number }

/** Rows as data, which the runner gives of SQL cells and DataFrames
 * (runners/python/src/python_runner/tables.py). */
export type TableOutput = {
  columns: { name: string; type: string }[]
  rows: unknown[][]
  /** Whether there are more rows than these. */
  truncated: boolean
}

/** A line of a traceback; `failed` marks the line that raised. */
export type TracebackLine = { text: string; failed: boolean }

/** How one result of a cell shows. */
export type OutputView =
  | { kind: 'table'; table: TableOutput }
  | { kind: 'printout'; text: string }
  | { kind: 'stderr'; text: string }
  | { kind: 'error'; name: string; message: string; traceback: TracebackLine[] }
  /** `code` when it reads as a dict, a list or JSON. */
  | { kind: 'value'; text: string; code: boolean }
  | { kind: 'markdown'; text: string }
  | { kind: 'image'; src: string }
  | { kind: 'frame'; html: string }
  | { kind: 'unsupported'; type: string }
  /** A SQL statement that returns no columns. */
  | { kind: 'done'; seconds: number | null }

/** Only an output of this type becomes a grid: any other HTML stays in its frame. */
export const TABLE_MEDIA_TYPE = 'application/vnd.ternakdata.table+json'
/** Scripts run, in an origin of their own: no allow-same-origin, so they reach neither the
 * console's page, its storage nor its cookies, and no forms, popups or top navigation. */
export const OUTPUT_FRAME_SANDBOX = 'allow-scripts'
/** What an output frame posts to its parent: its content's height. */
export const FRAME_HEIGHT_MESSAGE = 'ternakdata:output-height'
/** A longer printout is folded to this many lines. */
export const PRINTOUT_LINES = 12
/** A longer error message is cut: its traceback ends with the whole of it. */
const MESSAGE_LINES = 6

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

export function isSql(cell: NotebookCell): boolean {
  return cell.cell_type === 'code' && cell.metadata?.language === 'sql'
}

/** Whether the run stopped before this cell, as at a cell that failed. */
export function notRun(cell: NotebookCell): boolean {
  return cell.cell_type === 'code' && !cell.execution_count && text(cell.source).trim() !== ''
}

/**
 * What a cell gave, in order. What it prints comes in pieces, as it prints them: pieces that
 * follow each other are one printout.
 */
export function cellResults(cell: NotebookCell): OutputView[] {
  const outputs: NotebookOutput[] = []
  for (const output of cell.outputs ?? []) {
    const last = outputs.at(-1)
    if (output.output_type === 'stream' && last?.output_type === 'stream' && last.name === output.name) {
      outputs[outputs.length - 1] = { ...last, text: text(last.text) + text(output.text) }
    } else {
      outputs.push(output)
    }
  }
  const views = outputs
    .filter((output) => output.output_type !== 'stream' || text(output.text).trim() !== '')
    .map(outputView)
  if (isSql(cell) && cell.execution_count && outputs.every((output) => output.output_type === 'stream')) {
    views.push({ kind: 'done', seconds: cellSeconds(cell) })
  }
  return views
}

/** How long a cell ran, or null when the notebook does not say. */
function cellSeconds(cell: NotebookCell): number | null {
  const times = cell.metadata?.execution
  const seconds =
    (Date.parse(times?.['shell.execute_reply'] ?? '') - Date.parse(times?.['iopub.execute_input'] ?? '')) / 1000
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : null
}

/** How an output shows, by the richest of its media types the console shows. */
export function outputView(output: NotebookOutput): OutputView {
  if (output.output_type === 'stream') {
    const kind = output.name === 'stderr' ? 'stderr' : 'printout'
    return { kind, text: terminalText(text(output.text)) }
  }
  if (output.output_type === 'error') {
    return errorView(output)
  }
  const data = output.data ?? {}
  const media = (type: string) => (type in data ? text(data[type] as Text) : null)
  if (TABLE_MEDIA_TYPE in data) {
    const table = data[TABLE_MEDIA_TYPE]
    return isTable(table) ? { kind: 'table', table } : plainView(output)
  }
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
    return { kind: 'value', text: JSON.stringify(json, null, 2), code: true }
  }
  return plainView(output)
}

/** An output's plain text; without any, what the console cannot show. */
function plainView(output: NotebookOutput): OutputView {
  const data = output.data ?? {}
  if ('text/plain' in data) {
    const plain = stripAnsi(text(data['text/plain'] as Text))
    return { kind: 'value', text: plain, code: /^\s*[{[]/.test(plain) }
  }
  return { kind: 'unsupported', type: Object.keys(data).join(', ') || output.output_type }
}

function errorView(output: NotebookOutput): OutputView {
  const lines = (output.traceback ?? []).map(stripAnsi).join('\n').split('\n')
  const traceback = lines.map((line) => ({ text: line, failed: /^-+> *\d/.test(line) }))
  const hasTraceback = lines.some((line) => line.trim() !== '')
  const message = stripAnsi(output.evalue ?? '').trim()
  const messageLines = message.split('\n')
  const cut = hasTraceback && messageLines.length > MESSAGE_LINES
  return {
    kind: 'error',
    name: output.ename || 'Error',
    message: cut ? `${messageLines.slice(0, MESSAGE_LINES).join('\n')}\n…` : message,
    traceback: hasTraceback ? traceback : [],
  }
}

/** Whether a table output has the shape the runner gives it: the notebook may be anyone's. */
function isTable(value: unknown): value is TableOutput {
  const table = value as TableOutput | null
  return (
    typeof table === 'object' &&
    table !== null &&
    typeof table.truncated === 'boolean' &&
    Array.isArray(table.columns) &&
    table.columns.every((column) => typeof column?.name === 'string' && typeof column.type === 'string') &&
    Array.isArray(table.rows) &&
    table.rows.every((row) => Array.isArray(row) && row.length === table.columns.length)
  )
}

/** Text as a terminal leaves it: without colours, and of a line written over with \r, such as
 * a progress bar, only what was written last. */
function terminalText(value: string): string {
  return stripAnsi(value)
    .replace(/\r+\n/g, '\n')
    .split('\n')
    .map((line) => line.split('\r').findLast((part) => part !== '') ?? '')
    .join('\n')
    .replace(/\n+$/, '')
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
body { margin: 0; padding: 10px 14px; color: ${colors.text}; background: ${colors.background};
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
