import preview from '#.storybook/preview'
import type { ExecutedNotebook } from './notebook'
import { NotebookView } from './NotebookView'

// A 1×1 PNG, as matplotlib would give a (very small) chart.
const PIXEL = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='

const NOTEBOOK: ExecutedNotebook = {
  nbformat: 4,
  cells: [
    { cell_type: 'markdown', source: '# Daily sales\nOrders of **one day**, by size band.' },
    {
      cell_type: 'code',
      source: 'day = None\nmin_items = 1',
      metadata: { tags: ['parameters'] },
      execution_count: 1,
      outputs: [],
    },
    {
      cell_type: 'code',
      source: '# Parameters of this run\nfrom datetime import date as _date\nday = _date(2026, 12, 19)',
      metadata: { tags: ['injected-parameters'] },
      execution_count: 2,
      outputs: [],
    },
    {
      cell_type: 'code',
      source: 'select size_band, count(*) as orders from daily_sales group by 1',
      metadata: { language: 'sql' },
      execution_count: 3,
      outputs: [
        {
          output_type: 'display_data',
          data: {
            'text/plain': '  size_band  orders\n0     small       2\n1     large       1',
            // Shown in a sandboxed frame: its script runs there, apart from the console.
            'text/html':
              '<table><thead><tr><th>size_band</th><th>orders</th></tr></thead><tbody><tr><td>small</td><td>2</td></tr><tr><td>large</td><td>1</td></tr></tbody></table><script>document.body.append(" (a script ran in the frame)")</script>',
          },
        },
      ],
    },
    {
      cell_type: 'code',
      source: 'print("written", 3, "rows")\nchart()',
      execution_count: 4,
      outputs: [
        { output_type: 'stream', name: 'stdout', text: 'written 3 rows\n' },
        { output_type: 'display_data', data: { 'image/png': PIXEL, 'text/plain': '<Figure>' } },
      ],
    },
    {
      cell_type: 'code',
      source: 'export(day)',
      execution_count: 5,
      outputs: [
        {
          output_type: 'error',
          ename: 'PermissionError',
          evalue: 'The run has no catalog mart',
          traceback: [
            '\u001b[31mPermissionError\u001b[39m                           Traceback (most recent call last)',
            'Cell \u001b[32mIn[5]\u001b[39m, line 1\n----> 1 export(day)',
            '\u001b[31mPermissionError\u001b[39m: The run has no catalog mart',
          ],
        },
      ],
    },
    { cell_type: 'code', source: 'print("never")', execution_count: null, outputs: [] },
  ],
}

const meta = preview.meta({
  component: NotebookView,
  args: { notebook: NOTEBOOK },
})

/** A run that failed at its fifth cell: the cells after it did not run. */
export const FailedRun = meta.story()
