import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { Details } from '@/components/ui/Details'
import { EmptyState } from '@/components/ui/EmptyState'
import { sharedWithMeQuery } from '@/features/sharing/api'
import { EndpointCall } from '@/features/sharing/EndpointCall'
import { collectionNames, sharedEndpoints, typeLabel } from '@/features/sharing/endpoints'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/shared/$project/$endpoint')({
  staticData: { template: true },
  loader: ({ context }) => context.queryClient.ensureQueryData(sharedWithMeQuery()),
  component: SharedEndpointPage,
})

function SharedEndpointPage() {
  const { project, endpoint: id } = Route.useParams()
  const { data: collections } = useSuspenseQuery(sharedWithMeQuery())
  const shared = sharedEndpoints(collections).find(
    (each) => each.project.id === project && each.endpoint.id === id,
  )

  if (!shared) {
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
          No endpoint <code>{id}</code> of project <code>{project}</code> is shared with you.
        </EmptyState>
      </>
    )
  }
  const { endpoint } = shared

  return (
    <DetailPage
      kind="Shared endpoint"
      breadcrumb={[
        { label: 'Shared with me', to: '/shared' },
        { label: shared.project.display_name },
        { label: endpoint.display_name },
      ]}
      title={endpoint.display_name}
      summary={endpoint.description || undefined}
    >
      <Details>
        <dt>Project</dt>
        <dd>{shared.project.display_name}</dd>
        <dt>Collections</dt>
        <dd>{shared.collections.map((c) => c.display_name).join(', ')}</dd>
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
      {shared.callable ? (
        <EndpointCall
          place={{ project, id }}
          parameters={endpoint.parameters}
          maxRows={endpoint.max_rows}
        />
      ) : (
        <Banner tone="info" className="mb-0">
          <strong>{collectionNames(shared.collections)}</strong>: not open over HTTP now, so
          this endpoint cannot be called.
        </Banner>
      )}
    </DetailPage>
  )
}
