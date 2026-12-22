import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { ApiError } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  can,
  connectionQuery,
  connectorsQuery,
  useConnector,
  useDeleteConnection,
  useTestConnection,
} from '@/features/connections/api'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { createdSearch } from '@/lib/created'

export const Route = createFileRoute('/p/$project/connections/$connection')({
  staticData: { template: true },
  validateSearch: createdSearch,
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(connectionQuery(params.project, params.connection)),
        context.queryClient.ensureQueryData(connectorsQuery),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: ConnectionNotFound,
  component: ConnectionPage,
})

function ConnectionPage() {
  const { project, connection: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: connection } = useSuspenseQuery(connectionQuery(project, id))
  const connector = useConnector(connection.kind)
  const navigate = useNavigate()
  const check = useTestConnection(project, id)
  const remove = useDeleteConnection(project, id)
  const canManage = useCanManageProject(project)
  const params = { project, connection: id }

  return (
    <DetailPage
      kind="Connection"
      breadcrumb={[
        projectCrumb,
        { label: 'Connections', to: '/p/$project/connections', params: { project } },
        { label: connection.display_name },
      ]}
      title={connection.display_name}
      summary={
        <>
          {connector.title}
          {connection.address && (
            <>
              {' '}
              · <code>{connection.address}</code>
            </>
          )}
        </>
      }
      action={
        canManage &&
        can(connector, 'check') && (
          <Button type="button" disabled={check.isPending} onClick={() => check.mutate()}>
            <Icon name="check" />
            {check.isPending ? 'Checking…' : 'Check connection'}
          </Button>
        )
      }
      remove={
        canManage
          ? {
              noun: 'connection',
              name: connection.display_name,
              remove,
              onDeleted: () => void navigate({ to: '/p/$project/connections', params: { project } }),
              children: (
                <p>
                  This deletes the connection and its saved secret. Ingestions that use it must be
                  deleted, or changed to use another connection, first.
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        { label: 'Overview', to: '/p/$project/connections/$connection', params },
        ...(canManage
          ? [
              {
                label: 'Settings',
                to: '/p/$project/connections/$connection/settings' as const,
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
          Created connection <strong>{connection.display_name}</strong>.
        </Banner>
      )}
      {check.isSuccess && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={() => check.reset()}>
          Connected.
        </Banner>
      )}
      <ErrorMessage error={check.error} />
      <Outlet />
    </DetailPage>
  )
}

function ConnectionNotFound() {
  const { connection: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Connection</h1>
      <EmptyState title="Connection not found" className="m-8">
        There is no connection with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
