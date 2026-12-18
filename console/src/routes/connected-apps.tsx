import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { connectedAppsQuery, useDisconnectApp } from '@/features/oauth/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/Button'
import { formatDateTime } from '@/lib/format'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/connected-apps')({
  loader: ({ context }) => context.queryClient.ensureQueryData(connectedAppsQuery()),
  component: ConnectedAppsPage,
})

function ConnectedAppsPage() {
  const { data: apps } = useSuspenseQuery(connectedAppsQuery())
  const disconnect = useDisconnectApp()

  return (
    <>
      <PageHeader title="Connected apps" />
      <p className="text-muted">
        AI agents you signed in to Ternakdata&apos;s MCP server. Each acts as you, with your access.
        Disconnecting one signs it out at once; it asks you again at its next sign-in.
      </p>
      {apps.length === 0 ? (
        <EmptyState title="No connected apps" />
      ) : (
        <table>
          <thead>
            <tr>
              <th>App</th>
              <th>Connected</th>
              <th>Last used</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {apps.map((app) => (
              <tr key={app.id}>
                <td>
                  {app.client_name}
                  <br />
                  <small className="text-muted wrap-anywhere">{app.client_id}</small>
                </td>
                <td>{formatDateTime(app.created_at)}</td>
                <td>
                  {app.last_used_at ? (
                    formatDateTime(app.last_used_at)
                  ) : (
                    <span className="text-muted">Never</span>
                  )}
                </td>
                <td>
                  <Button
                    type="button"
                    variant="quiet"
                    size="sm"
                    disabled={disconnect.isPending}
                    onClick={() => disconnect.mutate(app.id)}
                  >
                    Disconnect
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorMessage error={disconnect.error} />
    </>
  )
}
