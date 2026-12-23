import type { QueryResult } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/Button'
import { DataGrid } from '@/components/ui/DataGrid'

/** The last run of the SQL editor: nothing yet, running, failed or its rows. */
export type QueryRunState =
  | { status: 'idle' }
  | { status: 'running' }
  | { status: 'failed'; error: Error; durationMs: number }
  | { status: 'succeeded'; result: QueryResult; durationMs: number }

/**
 * The SQL editor's results, below the editor: a status line (badge, row count, duration,
 * Download CSV) and the rows in a data grid.
 */
export function QueryResults({ run }: { run: QueryRunState }) {
  if (run.status === 'idle') {
    return <p className="m-0 px-6 py-4 text-muted max-md:px-4">Run a query to see its rows here.</p>
  }
  const result = run.status === 'succeeded' ? run.result : undefined
  const count = result?.rows.length ?? 0

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div
        role="status"
        className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border py-2 pr-4 pl-6 text-sm text-muted max-md:pl-4"
      >
        <StatusBadge status={run.status} />
        {result && (
          <span className="tabular-nums">
            {result.truncated
              ? `The first ${count.toLocaleString()} rows; there are more. Raise the row limit, or narrow the query.`
              : `${count.toLocaleString()} ${count === 1 ? 'row' : 'rows'}`}
          </span>
        )}
        {run.status !== 'running' && <span className="tabular-nums">{formatDuration(run.durationMs)}</span>}
        {result && count > 0 && (
          <Button type="button" variant="quiet" size="sm" className="ml-auto" onClick={() => downloadCsv(result)}>
            <Icon name="download" />
            Download CSV
          </Button>
        )}
      </div>
      {run.status === 'failed' && (
        <div className="px-6 py-4 max-md:px-4">
          <ErrorMessage error={run.error} />
        </div>
      )}
      {result && (
        <DataGrid columns={result.columns} rows={result.rows} label="Query results" className="min-h-0 flex-1" />
      )}
    </div>
  )
}

function formatDuration(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`
}

/** A CSV cell: quoted when it holds a comma, a quote or a line break; NULL is empty. */
function csvCell(value: unknown): string {
  if (value === null || value === undefined) {
    return ''
  }
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value)
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
}

/** Downloads the rows shown, with a header row of the column names. */
function downloadCsv(result: QueryResult) {
  const lines = [result.columns.map((column) => csvCell(column.name)), ...result.rows.map((row) => row.map(csvCell))]
  const blob = new Blob([lines.map((line) => line.join(',')).join('\r\n')], { type: 'text/csv' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'query-results.csv'
  link.click()
  URL.revokeObjectURL(url)
}
