import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent, type KeyboardEvent } from 'react'
import { catalogsQuery } from '../../../api/catalogs'
import { useRunQuery } from '../../../api/queries'
import { ErrorMessage } from '../../../components/ErrorMessage'
import { Icon } from '../../../components/Icon'
import { PageHeader } from '../../../components/PageHeader'
import { ResultTable } from '../../../components/ResultTable'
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
      <PageHeader title="Query" />
      <form className="card" onSubmit={submit}>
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
            <Icon name="play" />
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
      {run.data && !run.isPending && (
        <ResultTable result={run.data} whenTruncated="Raise the row limit, or narrow the query." />
      )}
    </>
  )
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
