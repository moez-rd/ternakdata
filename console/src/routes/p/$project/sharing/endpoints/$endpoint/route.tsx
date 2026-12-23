import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { ApiError } from '@/api/client'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { EmptyState } from '@/components/ui/EmptyState'
import { catalogsQuery } from '@/features/catalogs/api'
import { MissingGrants } from '@/features/grants/MissingGrants'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { endpointQuery, useDeleteEndpoint } from '@/features/sharing/api'
import { collectionNames } from '@/features/sharing/endpoints'
import { doneSearch } from '@/lib/done'

export const Route = createFileRoute('/p/$project/sharing/endpoints/$endpoint')({
  staticData: { template: true },
  validateSearch: doneSearch,
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(endpointQuery(params.project, params.endpoint)),
        context.queryClient.ensureQueryData(catalogsQuery(params.project)),
        context.queryClient.ensureQueryData(serviceAccountsQuery(params.project)),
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
  const { project, endpoint: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: endpoint } = useSuspenseQuery(endpointQuery(project, id))
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const remove = useDeleteEndpoint(project, id)
  const params = { project, endpoint: id }

  return (
    <DetailPage
      kind="Endpoint"
      breadcrumb={[
        projectCrumb,
        { label: 'Data sharing', to: '/p/$project/sharing/endpoints', params: { project } },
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
                void navigate({ to: '/p/$project/sharing/endpoints', params: { project } }),
              children: (
                <p>
                  {endpoint.collections.length === 0 ? (
                    'This deletes the endpoint. No collection holds it.'
                  ) : (
                    <>
                      This deletes the endpoint and takes it out of{' '}
                      <strong>{collectionNames(endpoint.collections)}</strong>: their consumers can
                      no longer call it.
                    </>
                  )}
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        {
          label: 'Overview',
          to: '/p/$project/sharing/endpoints/$endpoint',
          params,
        },
        ...(canManage
          ? [
              {
                label: 'Settings',
                to: '/p/$project/sharing/endpoints/$endpoint/settings' as const,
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
      {!endpoint.run_as.enabled && (
        <Banner tone="warn" className="mb-0">
          Every call is refused: service account <strong>{endpoint.run_as.name}</strong>, which it
          runs as, is disabled. An owner enables it or picks another one.
        </Banner>
      )}
      <MissingGrants
        project={project}
        account={endpoint.run_as}
        missing={endpoint.missing_grants}
        fails="Calls"
      />
      <Outlet />
    </DetailPage>
  )
}

function EndpointNotFound() {
  const { endpoint: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Endpoint</h1>
      <EmptyState title="Endpoint not found" className="m-8">
        There is no endpoint with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
