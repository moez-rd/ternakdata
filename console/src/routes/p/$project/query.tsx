import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent, type KeyboardEvent } from 'react'
import { catalogsQuery } from '@/features/catalogs/api'
import { useRunQuery } from '@/features/query/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { ResultTable } from '@/features/query/ResultTable'
import { Select } from '@/components/ui/Select'
import { loadSql, saveSql } from '@/features/query/savedSql'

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
      <Card as="form" onSubmit={submit}>
        {active.length === 0 ? (
          <p className="text-muted">This project has no active catalog to query yet.</p>
        ) : (
          <p className="text-muted">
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
        <label className="max-w-none">
          SQL
          <textarea
            className="resize-y font-mono text-code"
            rows={8}
            spellCheck={false}
            value={sql}
            placeholder={`SELECT * FROM ${active[0]?.slug ?? 'catalog'}.namespace.table`}
            onChange={(event) => setSql(event.target.value)}
            onKeyDown={onKeyDown}
          />
        </label>
        <div className="mb-2 flex items-center gap-4">
          <Button type="submit" disabled={!sql.trim() || run.isPending}>
            <Icon name="play" />
            {run.isPending ? 'Running…' : 'Run'}
          </Button>
          <label className="m-0 flex-row items-center gap-2">
            Rows
            <Select
              value={String(maxRows)}
              onValueChange={(value) => setMaxRows(Number(value))}
              options={ROW_LIMITS.map((limit) => ({
                value: String(limit),
                label: limit.toLocaleString(),
              }))}
              className="min-w-28"
            />
          </label>
          <small className="text-muted">Ctrl+Enter runs it too</small>
        </div>
        <ErrorMessage error={run.error} />
      </Card>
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
