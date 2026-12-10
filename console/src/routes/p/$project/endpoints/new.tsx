import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { catalogsQuery } from '../../../../api/catalogs'
import { useCreateEndpoint } from '../../../../api/endpoints'
import { useCanManageProject } from '../../../../api/members'
import { Card } from '../../../../components/Card'
import { EndpointForm } from '../../../../components/EndpointForm'
import { PageHeader } from '../../../../components/PageHeader'

export const Route = createFileRoute('/p/$project/endpoints/new')({
  // The catalogs its query may read.
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(catalogsQuery(params.project)),
  component: NewEndpointPage,
})

function NewEndpointPage() {
  const { project: projectSlug } = Route.useParams()
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/endpoints" params={{ project: projectSlug }}>
            Endpoints
          </Link>
        }
        title="New endpoint"
      />
      {canManage ? (
        <CreateEndpointForm projectSlug={projectSlug} />
      ) : (
        <p className="text-muted">Only the project owners create endpoints.</p>
      )}
    </>
  )
}

function CreateEndpointForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const create = useCreateEndpoint(projectSlug)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))

  return (
    <Card>
      <EndpointForm
        catalogs={catalogs.filter((c) => c.status === 'active').map((c) => c.slug)}
        pending={create.isPending}
        error={create.error}
        submitLabel="Create endpoint"
        onCancel={() => navigate({ to: '/p/$project/endpoints', params: { project: projectSlug } })}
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
    </Card>
  )
}
