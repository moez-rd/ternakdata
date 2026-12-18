import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Connection } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { connectionsQuery, connectorsQuery } from '@/features/connections/api'
import { useCanManageProject } from '@/features/projects/api'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/connections/')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(connectionsQuery(params.project)),
      context.queryClient.ensureQueryData(connectorsQuery),
    ]),
  component: ConnectionsPage,
})

function ConnectionsPage() {
  const { project } = Route.useParams()
  const { data: connections } = useSuspenseQuery(connectionsQuery(project))
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const canManage = useCanManageProject(project)
  const kindTitle = (kind: string) => connectors.find((c) => c.kind === kind)?.title ?? kind

  const create = canManage ? (
    <Link to="/p/$project/connections/new" params={{ project }} className={buttonStyles()}>
      <Icon name="plus" />
      Create connection
    </Link>
  ) : undefined

  const columns: ListColumn<Connection>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '28%',
      sortValue: (connection) => connection.display_name,
      cell: (connection) => (
        <Link to="/p/$project/connections/$connection" params={{ project, connection: connection.slug }}>
          {connection.display_name}
        </Link>
      ),
    },
    {
      header: 'Slug',
      width: '20%',
      sortValue: (connection) => connection.slug,
      cell: (connection) => <code>{connection.slug}</code>,
    },
    {
      header: 'Kind',
      width: '20%',
      sortValue: (connection) => kindTitle(connection.kind),
      cell: (connection) => kindTitle(connection.kind),
    },
    {
      header: 'Reads from',
      sortValue: (connection) => connection.address,
      cell: (connection) => <code>{connection.address}</code>,
    },
  ]

  return (
    <ListPage
      breadcrumb={[{ label: project, to: '/p/$project', params: { project } }, { label: 'Connections' }]}
      title="Connections"
      action={create}
      noun={['connection', 'connections']}
      rows={connections}
      columns={columns}
      rowKey={(connection) => connection.id}
      filterText={(connection) =>
        `${connection.display_name} ${connection.slug} ${kindTitle(connection.kind)} ${connection.address}`
      }
      filterPlaceholder="Filter by name, kind or address"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState
          title="No connections yet"
          action={
            canManage && (
              <Link to="/p/$project/connections/new" params={{ project }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                Create connection
              </Link>
            )
          }
        >
          {canManage
            ? 'A connection holds how to reach an external database, API or file store.'
            : 'The project owners create them.'}
        </EmptyState>
      }
    />
  )
}
