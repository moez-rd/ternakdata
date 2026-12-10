import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { connectionsQuery } from '../../../../api/connections'
import { useCanManageProject } from '../../../../api/members'
import { Icon } from '../../../../components/Icon'
import { PageHeader } from '../../../../components/PageHeader'
import { formatSource } from '../../../../lib/format'
import { buttonStyles } from '../../../../lib/styles'

export const Route = createFileRoute('/p/$project/connections/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(connectionsQuery(params.project)),
  component: ConnectionsPage,
})

function ConnectionsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: connections } = useSuspenseQuery(connectionsQuery(projectSlug))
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
        A connection is how to reach a database to copy data from. Pipelines use them.
      </p>
      {connections.length === 0 ? (
        <p className="text-muted">
          No connections yet
          {canManage ? '.' : '. The project owners add them.'}
        </p>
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
                <td>{connection.kind === 'postgres' ? 'PostgreSQL' : 'REST API'}</td>
                <td>
                  <code>{formatSource(connection.settings)}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
