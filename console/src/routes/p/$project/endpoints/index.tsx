import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { endpointsQuery } from '../../../../api/endpoints'
import { useCanManageProject } from '../../../../api/members'
import { Icon } from '../../../../components/Icon'
import { PageHeader } from '../../../../components/PageHeader'
import { buttonStyles } from '../../../../lib/styles'

export const Route = createFileRoute('/p/$project/endpoints/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(endpointsQuery(params.project)),
  component: EndpointsPage,
})

function EndpointsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        title="Endpoints"
        action={
          canManage && (
            <Link to="/p/$project/endpoints/new" params={{ project: projectSlug }} className={buttonStyles()}>
              <Icon name="plus" />
              New endpoint
            </Link>
          )
        }
      />
      <p className="text-muted">
        An endpoint publishes a query over HTTP: callers give values for its parameters and get its
        rows as JSON or CSV. Every member can call the project&apos;s endpoints; the owners define
        them and say who else may call one, such as a team or an app outside the project. Consumers
        see only the endpoints shared with them.
      </p>
      {endpoints.length === 0 ? (
        <p className="text-muted">
          No endpoints yet
          {canManage ? '.' : '. The project owners create them.'}
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Parameters</th>
              <th>Most rows</th>
            </tr>
          </thead>
          <tbody>
            {endpoints.map((endpoint) => (
              <tr key={endpoint.id}>
                <td>
                  <Link
                    to="/p/$project/endpoints/$endpoint"
                    params={{ project: projectSlug, endpoint: endpoint.slug }}
                  >
                    {endpoint.display_name}
                  </Link>
                  {endpoint.description && <div className="text-muted">{endpoint.description}</div>}
                </td>
                <td>
                  {endpoint.parameters.length === 0 ? (
                    <span className="text-muted">none</span>
                  ) : (
                    endpoint.parameters.map((parameter, index) => (
                      <span key={parameter.name}>
                        {index > 0 && ', '}
                        <code>{parameter.name}</code>
                      </span>
                    ))
                  )}
                </td>
                <td>{endpoint.max_rows.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
