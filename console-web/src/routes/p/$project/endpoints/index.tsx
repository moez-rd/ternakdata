import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { catalogsQuery } from '../../../../api/catalogs'
import { endpointsQuery, useCreateEndpoint } from '../../../../api/endpoints'
import { EndpointForm } from '../../../../components/EndpointForm'

export const Route = createFileRoute('/p/$project/endpoints/')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(endpointsQuery(params.project)),
      // For the new endpoint form: the catalogs its query may read.
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
    ]),
  component: EndpointsPage,
})

function EndpointsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(projectSlug))

  return (
    <>
      <p className="muted">
        An endpoint publishes a query over HTTP: callers give values for its parameters and get its
        rows as JSON or CSV. Members create endpoints and call them; the owners say who else may
        call one, such as a team or an app outside the project. They see only the endpoints shared
        with them.
      </p>
      {endpoints.length === 0 ? (
        <p className="muted">No endpoints yet; create the first one below.</p>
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
                  {endpoint.description && <div className="muted">{endpoint.description}</div>}
                </td>
                <td>
                  {endpoint.parameters.length === 0 ? (
                    <span className="muted">none</span>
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
      <CreateEndpointForm projectSlug={projectSlug} />
    </>
  )
}

function CreateEndpointForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const create = useCreateEndpoint(projectSlug)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))

  return (
    <section className="card">
      <h2>New endpoint</h2>
      <EndpointForm
        catalogs={catalogs.filter((c) => c.status === 'active').map((c) => c.slug)}
        pending={create.isPending}
        error={create.error}
        submitLabel="Create endpoint"
        onSubmit={(values) =>
          create.mutate(values, {
            onSuccess: (endpoint) =>
              navigate({
                to: '/p/$project/endpoints/$endpoint',
                params: { project: projectSlug, endpoint: endpoint.slug },
              }),
          })
        }
      />
    </section>
  )
}
