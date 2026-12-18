import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { sharedWithMeQuery } from '@/features/sharing/api'
import { Card } from '@/components/ui/Card'
import { Details } from '@/components/ui/Details'
import { EndpointCall } from '@/features/sharing/EndpointCall'
import { Banner } from '@/components/ui/Banner'
import { typeLabel } from '@/features/sharing/endpoints'

export const Route = createFileRoute('/shared/$project/$share/$endpoint')({
  loader: ({ context }) => context.queryClient.ensureQueryData(sharedWithMeQuery()),
  component: SharedEndpointPage,
})

function SharedEndpointPage() {
  const { project, share: shareSlug, endpoint: slug } = Route.useParams()
  const { data: shares } = useSuspenseQuery(sharedWithMeQuery())
  const share = shares.find((s) => s.project === project && s.slug === shareSlug)
  const endpoint = share?.endpoints.find((e) => e.slug === slug)

  if (!share || !endpoint) {
    return (
      <Card>
        <h2>Endpoint not found</h2>
        <p>
          No endpoint <code>{slug}</code> of share <code>{shareSlug}</code> in project{' '}
          <code>{project}</code> is shared with you.
        </p>
        <Link to="/shared">Back to what is shared with you</Link>
      </Card>
    )
  }

  return (
    <>
      <p className="mb-1 flex items-center gap-1.5 text-muted">
        <Link to="/shared">Shared with me</Link> / <code>{project}</code> /{' '}
        <code>{shareSlug}</code> / <code>{slug}</code>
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
      {share.protocols.includes('http') ? (
        <EndpointCall
          place={{ project, share: shareSlug, slug }}
          parameters={endpoint.parameters}
          maxRows={endpoint.max_rows}
        />
      ) : (
        <Banner tone="info">The share is not read over HTTP now, so this endpoint cannot be called.</Banner>
      )}
    </>
  )
}
