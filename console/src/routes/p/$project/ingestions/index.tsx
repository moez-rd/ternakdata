import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Ingestion } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { ingestionsQuery } from '@/features/ingestions/api'
import { useCanManageProject } from '@/features/projects/api'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/ingestions/')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(ingestionsQuery(params.project)),
  component: IngestionsPage,
})

function IngestionsPage() {
  const { project } = Route.useParams()
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(project))
  const canManage = useCanManageProject(project)

  const create = canManage ? (
    <Link to="/p/$project/ingestions/new" params={{ project }} className={buttonStyles()}>
      <Icon name="plus" />
      Create ingestion
    </Link>
  ) : undefined

  const columns: ListColumn<Ingestion>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '24%',
      sortValue: (ingestion) => ingestion.display_name,
      cell: (ingestion) => (
        <Link to="/p/$project/ingestions/$ingestion" params={{ project, ingestion: ingestion.slug }}>
          {ingestion.display_name}
        </Link>
      ),
    },
    {
      header: 'From',
      width: '18%',
      sortValue: (ingestion) => ingestion.connection,
      cell: (ingestion) => (
        <Link to="/p/$project/connections/$connection" params={{ project, connection: ingestion.connection }}>
          {ingestion.connection}
        </Link>
      ),
    },
    {
      header: 'Into',
      width: '24%',
      sortValue: (ingestion) => `${ingestion.catalog}.${ingestion.namespace}`,
      cell: (ingestion) => (
        <code>
          {ingestion.catalog}.{ingestion.namespace}
        </code>
      ),
    },
    {
      header: 'Tables',
      sortValue: (ingestion) => ingestion.tables.length,
      cell: (ingestion) =>
        ingestion.tables.length > 0 ? (
          ingestion.tables.join(', ')
        ) : (
          <span className="text-muted">-</span>
        ),
    },
  ]

  return (
    <ListPage
      breadcrumb={[{ label: project, to: '/p/$project', params: { project } }, { label: 'Ingestions' }]}
      title="Ingestions"
      action={create}
      noun={['ingestion', 'ingestions']}
      rows={ingestions}
      columns={columns}
      rowKey={(ingestion) => ingestion.id}
      filterText={(ingestion) =>
        `${ingestion.display_name} ${ingestion.slug} ${ingestion.connection} ${ingestion.catalog}.${ingestion.namespace} ${ingestion.tables.join(' ')}`
      }
      filterPlaceholder="Filter by name, connection, target or table"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState
          title="No ingestions yet"
          action={
            canManage && (
              <Link to="/p/$project/ingestions/new" params={{ project }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                Create ingestion
              </Link>
            )
          }
        >
          {canManage
            ? 'An ingestion copies tables or resources from a connection into a namespace.'
            : 'The project owners create them.'}
        </EmptyState>
      }
    />
  )
}
