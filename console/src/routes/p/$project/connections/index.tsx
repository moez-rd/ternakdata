import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { connectionsQuery } from '@/features/connections/api'
import { connectorsQuery } from '@/features/connections/api'
import { useCanManageProject } from '@/features/projects/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/p/$project/connections/')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(connectionsQuery(params.project)),
      context.queryClient.ensureQueryData(connectorsQuery),
    ]),
  component: ConnectionsPage,
})

function ConnectionsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: connections } = useSuspenseQuery(connectionsQuery(projectSlug))
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        title="Connections"
        action={
          canManage && (
            <Link to="/p/$project/connections/new" params={{ project: projectSlug }} className={buttonStyles()}>
              <Icon name="plus" />
              New connection
            </Link>
          )
        }
      />
      <p className="text-muted">
        A connection is how to reach a system to copy data from, such as a database or an API. Ingestions use them.
      </p>
      {connections.length === 0 ? (
        <EmptyState
          title="No connections"
          action={
            canManage && (
              <Link to="/p/$project/connections/new" params={{ project: projectSlug }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New connection
              </Link>
            )
          }
        >
          {!canManage && 'The project owners add them.'}
        </EmptyState>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Slug</th>
              <th>Kind</th>
              <th>Reads from</th>
            </tr>
          </thead>
          <tbody>
            {connections.map((connection) => (
              <tr key={connection.id}>
                <td>
                  <Link
                    to="/p/$project/connections/$connection"
                    params={{ project: projectSlug, connection: connection.slug }}
                  >
                    {connection.display_name}
                  </Link>
                </td>
                <td>
                  <code>{connection.slug}</code>
                </td>
                <td>{connectors.find((c) => c.kind === connection.kind)?.title ?? connection.kind}</td>
                <td>
                  <code>{connection.address}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
