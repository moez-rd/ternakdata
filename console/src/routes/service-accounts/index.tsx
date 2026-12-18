import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { ServiceAccount } from '@/api/client'
import { meQuery } from '@/api/me'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { EmptyState } from '@/components/ui/EmptyState'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/service-accounts/')({
  staticData: { template: true },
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

  if (!me.is_platform_admin) {
    return (
      <div className="flex flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={[{ label: 'Service accounts' }]} title="Service accounts" />
        <p className="m-0 text-muted">Only platform admins manage service accounts.</p>
      </div>
    )
  }

  return <ServiceAccountList />
}

function ServiceAccountList() {
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery())

  const create = (
    <Link to="/service-accounts/new" className={buttonStyles()}>
      <Icon name="plus" />
      Create service account
    </Link>
  )

  const columns: ListColumn<ServiceAccount>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '55%',
      sortValue: (account) => account.name,
      cell: (account) => (
        <Link to="/service-accounts/$account" params={{ account: account.id }}>
          {account.name}
        </Link>
      ),
    },
    {
      header: 'Created',
      sortValue: (account) => account.created_at,
      cell: (account) => (
        <span className="whitespace-nowrap tabular-nums">{formatDateTime(account.created_at)}</span>
      ),
    },
  ]

  return (
    <ListPage
      breadcrumb={[{ label: 'Service accounts' }]}
      title="Service accounts"
      action={create}
      noun={['service account', 'service accounts']}
      rows={accounts}
      columns={columns}
      rowKey={(account) => account.id}
      filterText={(account) => account.name}
      filterPlaceholder="Filter by name"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState
          title="No service accounts yet"
          action={
            <Link to="/service-accounts/new" className={buttonStyles('quiet')}>
              <Icon name="plus" />
              Create service account
            </Link>
          }
        >
          For an app or a scheduled job calling the API and MCP server with a token.
        </EmptyState>
      }
    />
  )
}
