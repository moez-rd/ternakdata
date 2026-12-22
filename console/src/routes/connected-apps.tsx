import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import type { ConnectedApp } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { connectedAppsQuery, useDisconnectApp } from '@/features/oauth/api'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/connected-apps')({
  staticData: { template: true },
  loader: ({ context }) => context.queryClient.ensureQueryData(connectedAppsQuery()),
  component: ConnectedAppsPage,
})

function ConnectedAppsPage() {
  const { data: apps } = useSuspenseQuery(connectedAppsQuery())
  const disconnect = useDisconnectApp()

  const columns: ListColumn<ConnectedApp>[] = [
    {
      header: 'App',
      rowHeader: true,
      width: '40%',
      sortValue: (app) => app.client_name,
      cell: (app) => (
        <div>
          <div>{app.client_name}</div>
          <span className="text-sm font-normal text-muted wrap-anywhere">{app.client_id}</span>
        </div>
      ),
    },
    {
      header: 'Connected',
      width: '22%',
      sortValue: (app) => app.created_at,
      cell: (app) => (
        <span className="whitespace-nowrap tabular-nums">{formatDateTime(app.created_at)}</span>
      ),
    },
    {
      header: 'Last used',
      width: '22%',
      sortValue: (app) => app.last_used_at,
      cell: (app) => (
        <span className="whitespace-nowrap tabular-nums">
          {app.last_used_at ? formatDateTime(app.last_used_at) : <span className="text-muted">-</span>}
        </span>
      ),
    },
    {
      header: 'Actions',
      cell: (app) => (
        <Button
          type="button"
          variant="quiet"
          size="sm"
          disabled={disconnect.isPending}
          onClick={() => disconnect.mutate(app.id)}
        >
          Disconnect
        </Button>
      ),
    },
  ]

  return (
    <ListPage
      breadcrumb={[{ label: 'Connected apps' }]}
      title="Connected apps"
      banner={disconnect.error ? <ErrorMessage error={disconnect.error} /> : undefined}
      noun={['connected app', 'connected apps']}
      rows={apps}
      columns={columns}
      rowKey={(app) => app.id}
      filterText={(app) => `${app.client_name} ${app.client_id}`}
      filterPlaceholder="Filter by app name or client ID"
      initialSort={{ column: 1, direction: 'descending' }}
      empty={
        <EmptyState title="No connected apps">
          AI agents you sign in to Ternakdata&apos;s MCP server appear here.
        </EmptyState>
      }
    />
  )
}
