import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { sharedEndpointsQuery } from '../../api/endpoints'

export const Route = createFileRoute('/shared/')({
  loader: ({ context }) => context.queryClient.ensureQueryData(sharedEndpointsQuery()),
  component: SharedPage,
})

function SharedPage() {
  const { data: endpoints } = useSuspenseQuery(sharedEndpointsQuery())

  return (
    <>
      <h1>Shared with me</h1>
      <p className="text-muted">
        Endpoints the owners of a project have shared with you: call them here, or from a script or
        an app with your token.
      </p>
      {endpoints.length === 0 ? (
        <p className="text-muted">Nothing is shared with you yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Project</th>
              <th>Parameters</th>
            </tr>
          </thead>
          <tbody>
            {endpoints.map((endpoint) => (
              <tr key={`${endpoint.project}/${endpoint.slug}`}>
                <td>
                  <Link
                    to="/shared/$project/$endpoint"
                    params={{
                      project: endpoint.project,
                      endpoint: endpoint.slug,
                    }}
                  >
                    {endpoint.display_name}
                  </Link>
                  {endpoint.description && <div className="text-muted">{endpoint.description}</div>}
                </td>
                <td>
                  <code>{endpoint.project}</code>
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
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
