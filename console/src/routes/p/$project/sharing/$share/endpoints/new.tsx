import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { shareQuery, useCreateEndpoint } from '@/features/sharing/api'
import { Card } from '@/components/ui/Card'
import { EndpointForm } from '@/features/sharing/EndpointForm'
import { PageHeader } from '@/components/PageHeader'

export const Route = createFileRoute('/p/$project/sharing/$share/endpoints/new')({
  // The share, and the catalogs its query may read.
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(shareQuery(params.project, params.share)),
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
    ]),
  component: NewEndpointPage,
})

function NewEndpointPage() {
  const { project: projectSlug, share } = Route.useParams()
  const { data: shareRead } = useSuspenseQuery(shareQuery(projectSlug, share))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/sharing/$share" params={{ project: projectSlug, share }}>
            {shareRead.display_name}
          </Link>
        }
        title="New endpoint"
      />
      {canManage ? (
        <CreateEndpointForm projectSlug={projectSlug} share={share} />
      ) : (
        <p className="text-muted">Only the project owners create endpoints.</p>
      )}
    </>
  )
}

function CreateEndpointForm({ projectSlug, share }: { projectSlug: string; share: string }) {
  const navigate = useNavigate()
  const create = useCreateEndpoint(projectSlug, share)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))

  return (
    <Card>
      <EndpointForm
        catalogs={catalogs.filter((c) => c.status === 'active').map((c) => c.slug)}
        pending={create.isPending}
        error={create.error}
        submitLabel="Create endpoint"
        onCancel={() =>
          navigate({ to: '/p/$project/sharing/$share', params: { project: projectSlug, share } })
        }
        onSubmit={(values) =>
          create.mutate(values, {
            onSuccess: (endpoint) =>
              navigate({
                to: '/p/$project/sharing/$share/endpoints/$endpoint',
                params: { project: projectSlug, share, endpoint: endpoint.slug },
              }),
          })
        }
      />
    </Card>
  )
}
