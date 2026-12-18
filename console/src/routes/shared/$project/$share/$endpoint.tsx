import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { Details } from '@/components/ui/Details'
import { EmptyState } from '@/components/ui/EmptyState'
import { sharedWithMeQuery } from '@/features/sharing/api'
import { EndpointCall } from '@/features/sharing/EndpointCall'
import { typeLabel } from '@/features/sharing/endpoints'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/shared/$project/$share/$endpoint')({
  staticData: { template: true },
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
      <>
        <h1 className="sr-only">Shared endpoint</h1>
        <EmptyState
          title="Endpoint not found"
          className="m-8"
          action={
            <Link to="/shared" className={buttonStyles('quiet')}>
              Back to Shared with me
            </Link>
          }
        >
          No endpoint <code>{slug}</code> of share <code>{shareSlug}</code> in project{' '}
          <code>{project}</code> is shared with you.
        </EmptyState>
      </>
    )
  }

  return (
    <DetailPage
      kind="Shared endpoint"
      breadcrumb={[
        { label: 'Shared with me', to: '/shared' },
        { label: `${project} / ${share.display_name}` },
        { label: endpoint.display_name },
      ]}
      title={endpoint.display_name}
      summary={endpoint.description || undefined}
    >
      <Details>
        <dt>Project</dt>
        <dd>
          <code>{project}</code>
        </dd>
        <dt>Share</dt>
        <dd>
          {share.display_name} (<code>{share.slug}</code>)
        </dd>
        <dt>Most rows</dt>
        <dd>{endpoint.max_rows.toLocaleString()} per call</dd>
        <dt>Parameters</dt>
        <dd>
          {endpoint.parameters.length === 0 ? (
            <span className="text-muted">-</span>
          ) : (
            endpoint.parameters.map((parameter) => (
              <div key={parameter.name}>
                <code>{parameter.name}</code>, {typeLabel(parameter.type).toLowerCase()}
                {parameter.default === null || parameter.default === undefined
                  ? ', required'
                  : `, by default ${parameter.default}`}
                {parameter.description && (
                  <span className="text-muted">: {parameter.description}</span>
                )}
              </div>
            ))
          )}
        </dd>
      </Details>
      {share.protocols.includes('http') ? (
        <EndpointCall
          place={{ project, share: shareSlug, slug }}
          parameters={endpoint.parameters}
          maxRows={endpoint.max_rows}
        />
      ) : (
        <Banner tone="info" className="mb-0">
          The share is not read over HTTP now, so this endpoint cannot be called.
        </Banner>
      )}
    </DetailPage>
  )
}
