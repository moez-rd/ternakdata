import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { tableQuery } from '@/features/catalogs/api'
import { ApiError } from '@/api/client'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import {
  Collapsible,
  CollapsiblePanel,
  CollapsibleTrigger,
} from '@/components/ui/Collapsible'
import { Details } from '@/components/ui/Details'
import { Icon } from '@/components/Icon'
import { formatDateTime } from '@/lib/format'
import { saveSql } from '@/features/query/savedSql'

// The path after tables/ is the namespace's levels, then the table: tables/sales/bronze/orders.
export const Route = createFileRoute('/p/$project/catalogs/$catalog/tables/$')({
  loader: async ({ context, params }) => {
    const { namespace, table } = splitPath(params._splat)
    if (namespace.length === 0) {
      throw notFound()
    }
    try {
      await context.queryClient.ensureQueryData(
        tableQuery(params.project, params.catalog, namespace, table),
      )
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: TableNotFound,
  component: TablePage,
})

function splitPath(path: string | undefined): { namespace: string[]; table: string } {
  const levels = (path ?? '').split('/').filter((level) => level !== '')
  return { namespace: levels.slice(0, -1), table: levels.at(-1) ?? '' }
}

/** An identifier as Spark SQL takes it: in backticks unless it is a plain word. */
function quote(identifier: string): string {
  return /^[A-Za-z_][A-Za-z0-9_]*$/.test(identifier)
    ? identifier
    : `\`${identifier.replaceAll('`', '``')}\``
}

function TablePage() {
  const { project: projectSlug, catalog, _splat } = Route.useParams()
  const { namespace, table: name } = splitPath(_splat)
  const { data: table } = useSuspenseQuery(tableQuery(projectSlug, catalog, namespace, name))
  const navigate = useNavigate()
  const snapshot = table.current_snapshot
  const properties = Object.entries(table.properties).sort(([a], [b]) => a.localeCompare(b))

  function openInQuery() {
    const sqlName = [catalog, ...namespace, name].map(quote).join('.')
    // Replaces what the Query page held: the button says what it does.
    saveSql(projectSlug, `SELECT * FROM ${sqlName} LIMIT 100`)
    navigate({ to: '/p/$project/query', params: { project: projectSlug } })
  }

  return (
    <>
      <p className="mb-1 flex items-center gap-1.5 text-muted">
        <Link to="/p/$project/catalogs/$catalog" params={{ project: projectSlug, catalog }}>
          {catalog}
        </Link>{' '}
        / {namespace.join('.')}
      </p>
      <Card>
        <h2>{name}</h2>
        <Details>
          <dt>In queries</dt>
          <dd>
            <code>{table.sql_name}</code>
          </dd>
          <dt>Rows</dt>
          <dd>{snapshot?.total_records?.toLocaleString() ?? (snapshot ? 'unknown' : '0')}</dd>
          <dt>Last change</dt>
          <dd>
            {snapshot ? (
              <>
                {formatDateTime(snapshot.committed_at)}
                {snapshot.operation && <span className="text-muted"> ({snapshot.operation})</span>}
              </>
            ) : (
              <span className="text-muted">none yet: the table is empty</span>
            )}
          </dd>
          <dt>Snapshots</dt>
          <dd>{table.snapshot_count.toLocaleString()}</dd>
          <dt>Partitioned by</dt>
          <dd>
            {table.partitioning.length > 0 ? (
              <code>{table.partitioning.join(', ')}</code>
            ) : (
              <span className="text-muted">not partitioned</span>
            )}
          </dd>
          <dt>Format</dt>
          <dd>Iceberg v{table.format_version}</dd>
          <dt>Location</dt>
          <dd>
            <code>{table.location}</code>
          </dd>
        </Details>
        <div className="mt-4 mb-2 flex items-center gap-4">
          <Button type="button" onClick={openInQuery}>
            Open in Query
          </Button>
          <small className="text-muted">Replaces the SQL on the Query page with a SELECT of this table.</small>
        </div>
      </Card>
      <Card>
        <h2>Columns</h2>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Type</th>
              <th>Required</th>
              <th>Description</th>
            </tr>
          </thead>
          <tbody>
            {table.columns.map((column) => (
              <tr key={column.name}>
                <td>
                  <code>{column.name}</code>
                </td>
                <td>
                  <code>{column.type}</code>
                </td>
                <td>{column.required ? 'yes' : ''}</td>
                <td>{column.doc}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {properties.length > 0 && (
        <Card>
          <Collapsible>
            <CollapsibleTrigger className="font-semibold">
              <Icon
                name="chevron-right"
                className="text-muted transition-transform [[data-panel-open]_&]:rotate-90"
              />
              Table properties ({properties.length})
            </CollapsibleTrigger>
            <CollapsiblePanel>
              <table>
                <tbody>
                  {properties.map(([key, value]) => (
                    <tr key={key}>
                      <td>
                        <code>{key}</code>
                      </td>
                      <td>
                        <code>{value}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CollapsiblePanel>
          </Collapsible>
        </Card>
      )}
    </>
  )
}

function TableNotFound() {
  const { project: projectSlug, catalog, _splat } = Route.useParams()

  return (
    <Card>
      <h2>Table not found</h2>
      <p>
        The catalog <code>{catalog}</code> has no table <code>{_splat?.replaceAll('/', '.')}</code>.
      </p>
      <Link to="/p/$project/catalogs/$catalog" params={{ project: projectSlug, catalog }}>
        Back to the catalog
      </Link>
    </Card>
  )
}
