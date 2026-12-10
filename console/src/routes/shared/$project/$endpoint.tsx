import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { sharedEndpointsQuery } from '../../../api/endpoints'
import { Card } from '../../../components/Card'
import { Details } from '../../../components/Details'
import { EndpointCall } from '../../../components/EndpointCall'
import { typeLabel } from '../../../lib/endpoints'

export const Route = createFileRoute('/shared/$project/$endpoint')({
  loader: ({ context }) => context.queryClient.ensureQueryData(sharedEndpointsQuery()),
  component: SharedEndpointPage,
})

function SharedEndpointPage() {
  const { project, endpoint: slug } = Route.useParams()
  const { data: endpoints } = useSuspenseQuery(sharedEndpointsQuery())
  const endpoint = endpoints.find((e) => e.project === project && e.slug === slug)

  if (!endpoint) {
    return (
      <Card>
        <h2>Endpoint not found</h2>
        <p>
          No endpoint <code>{slug}</code> of project <code>{project}</code> is shared with you.
        </p>
        <Link to="/shared">Back to what is shared with you</Link>
      </Card>
    )
  }

  return (
    <>
      <p className="mb-1 flex items-center gap-1.5 text-muted">
        <Link to="/shared">Shared with me</Link> / <code>{project}</code> / <code>{slug}</code>
      </p>
      <Card>
        <h2>{endpoint.display_name}</h2>
        {endpoint.description && <p>{endpoint.description}</p>}
        <Details>
          <dt>Parameters</dt>
          <dd>
            {endpoint.parameters.length === 0
              ? 'none'
              : endpoint.parameters.map((parameter) => (
                  <div key={parameter.name}>
                    <code>{parameter.name}</code>, {typeLabel(parameter.type).toLowerCase()}
                    {parameter.default === null || parameter.default === undefined
                      ? ', required'
                      : `, by default ${parameter.default}`}
                    {parameter.description && (
                      <span className="text-muted">: {parameter.description}</span>
                    )}
                  </div>
                ))}
          </dd>
          <dt>Most rows</dt>
          <dd>{endpoint.max_rows.toLocaleString()} per call</dd>
        </Details>
      </Card>
      <EndpointCall
        project={project}
        slug={slug}
        parameters={endpoint.parameters}
        maxRows={endpoint.max_rows}
      />
    </>
  )
}
