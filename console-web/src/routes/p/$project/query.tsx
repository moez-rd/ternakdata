import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent, type KeyboardEvent } from 'react'
import { catalogsQuery } from '../../../api/catalogs'
import type { QueryResult } from '../../../api/client'
import { useRunQuery } from '../../../api/queries'
import { ErrorMessage } from '../../../components/ErrorMessage'
import { loadSql, saveSql } from '../../../lib/savedSql'

export const Route = createFileRoute('/p/$project/query')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(catalogsQuery(params.project)),
  component: QueryPage,
})

const ROW_LIMITS = [100, 1000, 10000]

function QueryPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))
  const active = catalogs.filter((catalog) => catalog.status === 'active')
  const [sql, setSql] = useSavedSql(projectSlug)
  const [maxRows, setMaxRows] = useState(1000)
  const run = useRunQuery(projectSlug)

  function submit(event?: FormEvent) {
    event?.preventDefault()
    if (sql.trim() && !run.isPending) {
      run.mutate({ sql, max_rows: maxRows })
    }
  }

  // Ctrl+Enter (Cmd+Enter on a Mac) runs the query, as in most SQL editors.
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      submit(event)
    }
  }

  return (
    <>
      <form className="card" onSubmit={submit}>
        <h2>Query</h2>
        {active.length === 0 ? (
          <p className="muted">This project has no active catalog to query yet.</p>
        ) : (
          <p className="muted">
            One Spark SQL query that reads data. Name tables in full, as{' '}
            <code>catalog.namespace.table</code>, with{' '}
            {active.map((catalog, index) => (
              <span key={catalog.id}>
                {index > 0 && ', '}
                <code>{catalog.slug}</code>
              </span>
            ))}{' '}
            as the catalog.
          </p>
        )}
        <label className="wide">
          SQL
          <textarea
            className="sql"
            rows={8}
            spellCheck={false}
            value={sql}
            placeholder={`SELECT * FROM ${active[0]?.slug ?? 'catalog'}.namespace.table`}
            onChange={(event) => setSql(event.target.value)}
            onKeyDown={onKeyDown}
          />
        </label>
        <div className="actions">
          <button type="submit" disabled={!sql.trim() || run.isPending}>
            {run.isPending ? 'Running…' : 'Run'}
          </button>
          <label className="inline">
            Rows
            <select value={maxRows} onChange={(event) => setMaxRows(Number(event.target.value))}>
              {ROW_LIMITS.map((limit) => (
                <option key={limit} value={limit}>
                  {limit.toLocaleString()}
                </option>
              ))}
            </select>
          </label>
          <small className="muted">Ctrl+Enter runs it too</small>
        </div>
        <ErrorMessage error={run.error} />
      </form>
      {run.data && !run.isPending && <ResultTable result={run.data} />}
    </>
  )
}

function ResultTable({ result }: { result: QueryResult }) {
  const count = result.rows.length

  return (
    <section className="card">
      <p className="muted result-summary">
        {result.truncated
          ? `The first ${count.toLocaleString()} rows; the query returned more. ` +
            'Raise the row limit, or narrow the query.'
          : `${count.toLocaleString()} ${count === 1 ? 'row' : 'rows'}`}
      </p>
      <div className="result">
        <table>
          <thead>
            <tr>
              {result.columns.map((column, index) => (
                <th key={index}>
                  {column.name} <small className="type">{column.type}</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result.rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {row.map((value, index) => (
                  <td key={index}>
                    <Value value={value} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** A value as the API gives it: arrays, maps and structs come as JSON. */
function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return <span className="muted">NULL</span>
  }
  if (typeof value === 'object') {
    return <code>{JSON.stringify(value)}</code>
  }
  return <>{String(value)}</>
}

/** The SQL being written, kept per project in this browser tab (see lib/savedSql). */
function useSavedSql(project: string) {
  const [sql, setSql] = useState(() => loadSql(project))

  function update(value: string) {
    setSql(value)
    saveSql(project, value)
  }

  return [sql, update] as const
}
