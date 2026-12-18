import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { ApiError } from '@/api/client'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { tableQuery } from '@/features/catalogs/api'
import { copyPath } from '@/features/catalogs/copyPath'
import { breadcrumb, fromNamespaceParam, sqlName } from '@/features/catalogs/paths'
import { ingestionsQuery } from '@/features/ingestions/api'
import { saveSql } from '@/features/query/savedSql'

// A table: its Columns, Sample data and Details, each tab a route.
export const Route = createFileRoute('/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table')({
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(
        tableQuery(params.project, params.catalog, fromNamespaceParam(params.namespace), params.table),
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

function TablePage() {
  const params = Route.useParams()
  const { project, catalog, table: name } = params
  const namespace = fromNamespaceParam(params.namespace)
  const { data: table } = useSuspenseQuery(tableQuery(project, catalog, namespace, name))
  const navigate = useNavigate()
  const rows = table.current_snapshot ? table.current_snapshot.total_records : 0
  // The ingestion that writes the table, if one does; a transformation's tables are not listed.
  const { data: ingestions } = useQuery(ingestionsQuery(project))
  const loadedBy = ingestions?.find(
    (ingestion) =>
      ingestion.catalog === catalog &&
      ingestion.namespace === namespace.join('.') &&
      ingestion.tables.includes(name),
  )

  function query() {
    // Replaces what the SQL editor held: the button says what it does.
    saveSql(project, `SELECT * FROM ${sqlName(catalog, namespace, name)} LIMIT 100`)
    void navigate({ to: '/p/$project/query', params: { project } })
  }

  const summary = (rows !== null || loadedBy) && (
    <>
      {rows !== null && `${rows.toLocaleString()} ${rows === 1 ? 'row' : 'rows'}`}
      {rows !== null && loadedBy && ' · '}
      {loadedBy && (
        <>
          Loaded by the ingestion{' '}
          <Link to="/p/$project/ingestions/$ingestion" params={{ project, ingestion: loadedBy.slug }}>
            {loadedBy.display_name}
          </Link>
        </>
      )}
    </>
  )

  return (
    <DetailPage
      kind="Table"
      breadcrumb={breadcrumb(project, [catalog, ...namespace, name])}
      title={name}
      summary={summary || undefined}
      action={
        <>
          <Button type="button" variant="quiet" onClick={() => copyPath(table.sql_name, 'Name')}>
            <Icon name="copy" />
            Copy name
          </Button>
          <Button type="button" onClick={query}>
            <Icon name="query" />
            Query
          </Button>
        </>
      }
      tabs={[
        { label: 'Columns', to: '/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table', params },
        {
          label: 'Sample data',
          to: '/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table/sample',
          params,
        },
        { label: 'Details', to: '/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table/details', params },
      ]}
    >
      <Outlet />
    </DetailPage>
  )
}

function TableNotFound() {
  const { catalog, namespace, table } = Route.useParams()
  return (
    <EmptyState title="Table not found" className="m-8">
      There is no table <code>{[catalog, namespace, table].join('.')}</code>.
    </EmptyState>
  )
}
