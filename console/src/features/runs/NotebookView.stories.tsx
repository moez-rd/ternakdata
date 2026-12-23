import preview from '#.storybook/preview'
import { type ExecutedNotebook, type NotebookCell, type NotebookOutput, TABLE_MEDIA_TYPE, type TableOutput } from './notebook'
import { NotebookView } from './NotebookView'

/** A chart as matplotlib draws it: black text, and no background of its own. */
const CHART =
  '<svg xmlns="http://www.w3.org/2000/svg" width="420" height="200" font-family="sans-serif" font-size="12"><path d="M50 20H400V170H50Z" fill="none" stroke="#222"/><path d="M90 40H200V170H90ZM250 117H360V170H250Z" fill="#1f77b4"/><text x="145" y="188" text-anchor="middle">small</text><text x="305" y="188" text-anchor="middle">large</text></svg>'

/** A notebook whose code cells ran in order, but those with a null number. */
function numbered(...cells: NotebookCell[]): ExecutedNotebook {
  let count = 0
  return {
    nbformat: 4,
    cells: cells.map((cell) =>
      cell.cell_type === 'code' && cell.execution_count !== null ? { ...cell, execution_count: ++count } : cell,
    ),
  }
}

const python = (source: string, ...outputs: NotebookOutput[]): NotebookCell => ({ cell_type: 'code', source, outputs })
const sql = (source: string, ...outputs: NotebookOutput[]): NotebookCell => ({
  ...python(source, ...outputs),
  metadata: { language: 'sql' },
})
const markdown = (source: string): NotebookCell => ({ cell_type: 'markdown', source })
const shown = (data: Record<string, unknown>): NotebookOutput => ({ output_type: 'display_data', data })
const table = (value: TableOutput) =>
  shown({ [TABLE_MEDIA_TYPE]: value, 'text/html': '<table></table>', 'text/plain': 'a table' })
const printed = (text: string, name = 'stdout'): NotebookOutput => ({ output_type: 'stream', name, text })

const ORDER_COLUMNS = [
  { name: 'order_id', type: 'bigint' },
  { name: 'status', type: 'string' },
  { name: 'amount', type: 'decimal(12,2)' },
  { name: 'weight_kg', type: 'double' },
  { name: 'ordered_on', type: 'date' },
  { name: 'items', type: 'array<string>' },
]

const orders = (count: number, truncated = false): TableOutput => ({
  columns: ORDER_COLUMNS,
  rows: Array.from({ length: count }, (_, index) => [
    1001 + index,
    index % 4 === 0 ? 'shipped' : 'delivered',
    index % 7 === 0 ? null : (20 + ((index * 37) % 380)).toFixed(2),
    index % 9 === 0 ? 'nan' : ((index * 13) % 480) / 10,
    `2026-12-${String(1 + (index % 19)).padStart(2, '0')}`,
    ['feed', index % 2 === 0 ? 'rope' : 'bell'],
  ]),
  truncated,
})

const BANDS: TableOutput = {
  columns: [
    { name: 'size_band', type: 'string' },
    { name: 'orders', type: 'bigint' },
  ],
  rows: [
    ['small', 42],
    ['large', 17],
  ],
  truncated: false,
}

const FAILURE: NotebookOutput = {
  output_type: 'error',
  ename: 'PermissionError',
  evalue: 'The run has no catalog mart',
  traceback: [
    '\u001b[31mPermissionError\u001b[39m                           Traceback (most recent call last)',
    'Cell \u001b[32mIn[5]\u001b[39m, line 2\n      1 day = date(2026, 12, 19)\n----> 2 export(day)\n      3 print("exported")',
    '\u001b[31mPermissionError\u001b[39m: The run has no catalog mart',
  ],
}

const meta = preview.meta({
  component: NotebookView,
  args: { notebook: numbered() },
})

/** A run that failed at its fifth cell: the cells after it did not run. */
export const FailedRun = meta.story({
  args: {
    notebook: numbered(
      markdown('# Daily sales\nOrders of **one day**, by size band.'),
      { ...python('day = None\nmin_items = 1'), metadata: { tags: ['parameters'] } },
      {
        ...python('# Parameters of this run\nfrom datetime import date as _date\nday = _date(2026, 12, 19)'),
        metadata: { tags: ['injected-parameters'] },
      },
      sql('select size_band, count(*) as orders\nfrom daily_sales\ngroup by size_band', table(BANDS)),
      { cell_type: 'raw', source: 'A raw cell, as a notebook of another tool may have.' },
      python('print("written", 3, "rows")', printed('written 3 rows\n')),
      python('day = date(2026, 12, 19)\nexport(day)\nprint("exported")', FAILURE),
      { ...python('print("never")'), execution_count: null },
      { ...sql('select * from daily_sales'), execution_count: null },
    ),
  },
})

/** A thousand rows and more, no rows, and a table of a wrong shape. */
export const Tables = meta.story({
  args: {
    notebook: numbered(
      sql('select * from orders\norder by order_id', table(orders(1000, true))),
      sql("select * from orders\nwhere status = 'lost'", table({ ...orders(0) })),
      python('orders.toPandas().head(1)', table(orders(1))),
      python('broken()', shown({ [TABLE_MEDIA_TYPE]: { columns: 'orders', rows: 3 } })),
    ),
  },
})

export const Printouts = meta.story({
  args: {
    notebook: numbered(
      python(
        'bands.show()',
        printed(
          '+---------+------+\n|size_band|orders|\n+---------+------+\n|    small|    42|\n|    large|    17|\n+---------+------+\n\n',
        ),
      ),
      python(
        'for part in write(sales):\n    print(part)',
        ...Array.from({ length: 48 }, (_, index) =>
          printed(`partition ${index + 1} of 48   ${1100 + ((index * 379) % 900)} rows written to lab.analytics.daily_sales on s3://lab/analytics/daily_sales\n`),
        ),
      ),
      python(
        'df = read_scale_files()',
        printed('UserWarning: 3 files have no header row. The first row was used as data.\n', 'stderr'),
      ),
    ),
  },
})

export const Values = meta.story({
  args: {
    notebook: numbered(
      python('sales.count()', shown({ 'text/plain': '1284' })),
      python(
        'summary(sales)',
        shown({ 'text/plain': "{'day': '2026-12-19',\n 'orders': 59,\n 'bands': {'small': 42, 'large': 17},\n 'complete': True}" }),
      ),
      python('display(JSON(settings))', shown({ 'application/json': { day: '2026-12-19', orders: 59 } })),
      python(
        'display(Markdown(report(day)))',
        shown({ 'text/markdown': '## Report of 19 December\n**59 orders** came in.\n\n- small: 42\n- large: 17' }),
      ),
    ),
  },
})

/** An image is on white in both themes. HTML runs in a sandboxed frame, a table in it too. */
export const ImagesAndHtml = meta.story({
  args: {
    notebook: numbered(
      python('plot_bands(bands)', shown({ 'image/svg+xml': CHART, 'text/plain': '<Figure>' })),
      python(
        'bands.style.bar()',
        shown({
          'text/html':
            '<table><tr><th>size_band</th><th>orders</th></tr><tr><td>small</td><td>42</td></tr></table><script>document.body.append("A script ran in the frame.")</script>',
        }),
      ),
    ),
  },
})

export const NotSupportedAndNoRows = meta.story({
  args: {
    notebook: numbered(
      python('display(herd_map)', shown({ 'application/geo+json': {} })),
      {
        ...sql('insert into daily_sales\nselect * from staged'),
        metadata: {
          language: 'sql',
          execution: {
            'iopub.execute_input': '2026-12-19T07:00:00.000Z',
            'shell.execute_reply': '2026-12-19T07:00:02.400Z',
          },
        },
      },
    ),
  },
})

/** In the order the code gave them, each under a line of its own. */
export const SeveralResults = meta.story({
  args: {
    notebook: numbered(
      python(
        'print("written", 59, "rows")\ndisplay(bands)\nplot_bands(bands)',
        printed('written 59 rows\n'),
        table(BANDS),
        shown({ 'image/svg+xml': CHART }),
      ),
    ),
  },
})
