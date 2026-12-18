import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/service-accounts/')({
  loader: async ({ context }) => {
    const me = await context.queryClient.ensureQueryData(meQuery())
    if (me.is_platform_admin) {
      await context.queryClient.ensureQueryData(serviceAccountsQuery())
    }
  },
  component: ServiceAccountsPage,
})

function ServiceAccountsPage() {
  const { data: me } = useSuspenseQuery(meQuery())

  return (
    <>
      <PageHeader
        title="Service accounts"
        action={
          me.is_platform_admin && (
            <Link to="/service-accounts/new" className={buttonStyles()}>
              <Icon name="plus" />
              New service account
            </Link>
          )
        }
      />
      {me.is_platform_admin ? (
        <ServiceAccountList />
      ) : (
        <p className="text-muted">Only platform admins manage service accounts.</p>
      )}
    </>
  )
}

function ServiceAccountList() {
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery())

  return (
    <>
      <p className="text-muted">
        For an app or a scheduled job. It calls the API and the MCP server with a token from its
        page. Project owners give it access by adding it to their project's members or to an
        endpoint's consumers. An AI agent that acts for a person signs in as that person instead,
        under Connected apps.
      </p>
      {accounts.length === 0 ? (
        <EmptyState
          title="No service accounts"
          action={
            <Link to="/service-accounts/new" className={buttonStyles('quiet')}>
              <Icon name="plus" />
              New service account
            </Link>
          }
        />
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {accounts.map((account) => (
              <tr key={account.id}>
                <td>
                  <Link to="/service-accounts/$account" params={{ account: account.id }}>
                    {account.name}
                  </Link>
                </td>
                <td>{formatDateTime(account.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
