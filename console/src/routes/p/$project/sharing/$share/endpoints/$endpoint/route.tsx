import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { ApiError } from '@/api/client'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { EmptyState } from '@/components/ui/EmptyState'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { endpointQuery, shareQuery, useDeleteEndpoint } from '@/features/sharing/api'
import { createdSearch } from '@/lib/created'

export const Route = createFileRoute('/p/$project/sharing/$share/endpoints/$endpoint')({
  staticData: { template: true },
  validateSearch: createdSearch,
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(shareQuery(params.project, params.share)),
        context.queryClient.ensureQueryData(
          endpointQuery(params.project, params.share, params.endpoint),
        ),
        context.queryClient.ensureQueryData(catalogsQuery(params.project)),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: EndpointNotFound,
  component: EndpointPage,
})

function EndpointPage() {
  const { project, share, endpoint: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: shareRead } = useSuspenseQuery(shareQuery(project, share))
  const { data: endpoint } = useSuspenseQuery(endpointQuery(project, share, id))
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const remove = useDeleteEndpoint(project, share, id)
  const params = { project, share, endpoint: id }

  return (
    <DetailPage
      kind="Endpoint"
      breadcrumb={[
        projectCrumb,
        { label: 'Data sharing', to: '/p/$project/sharing', params: { project } },
        {
          label: shareRead.display_name,
          to: '/p/$project/sharing/$share',
          params: { project, share },
        },
        { label: endpoint.display_name },
      ]}
      title={endpoint.display_name}
      summary={endpoint.description || undefined}
      remove={
        canManage
          ? {
              noun: 'endpoint',
              name: endpoint.display_name,
              remove,
              onDeleted: () =>
                void navigate({ to: '/p/$project/sharing/$share', params: { project, share } }),
              children: (
                <p>This deletes the endpoint: the share&apos;s consumers can no longer call it.</p>
              ),
            }
          : undefined
      }
      tabs={[
        {
          label: 'Overview',
          to: '/p/$project/sharing/$share/endpoints/$endpoint',
          params,
        },
        ...(canManage
          ? [
              {
                label: 'Settings',
                to: '/p/$project/sharing/$share/endpoints/$endpoint/settings' as const,
                params,
              },
            ]
          : []),
      ]}
    >
      {created && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => void navigate({ to: '.', search: {}, replace: true })}
        >
          Created endpoint <strong>{endpoint.display_name}</strong>.
        </Banner>
      )}
      <Outlet />
    </DetailPage>
  )
}

function EndpointNotFound() {
  const { share, endpoint: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Endpoint</h1>
      <EmptyState title="Endpoint not found" className="m-8">
        There is no endpoint <code>{id}</code> in share <code>{share}</code> of this project.
      </EmptyState>
    </>
  )
}
