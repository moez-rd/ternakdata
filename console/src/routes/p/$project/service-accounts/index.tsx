import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import type { ServiceAccount } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { CreateServiceAccountDialog } from '@/features/service-accounts/dialogs'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/service-accounts/')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(serviceAccountsQuery(params.project)),
  component: ServiceAccountsPage,
})

function ServiceAccountsPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery(project))
  const canManage = useCanManageProject(project)
  const navigate = useNavigate()
  const [creating, setCreating] = useState(false)

  const columns: ListColumn<ServiceAccount>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '45%',
      sortValue: (account) => account.name,
      cell: (account) => (
        <span className="inline-flex flex-wrap items-center gap-2">
          <Link
            to="/p/$project/service-accounts/$account"
            params={{ project, account: account.id }}
          >
            {account.name}
          </Link>
          {!account.enabled && <Badge>disabled</Badge>}
        </span>
      ),
    },
    {
      header: 'ID',
      cell: (account) => <code>{account.id}</code>,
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
    <>
      <ListPage
        breadcrumb={[projectCrumb, { label: 'Service accounts' }]}
        title="Service accounts"
        action={
          canManage && (
            <Button type="button" onClick={() => setCreating(true)}>
              <Icon name="plus" />
              Create service account
            </Button>
          )
        }
        noun={['service account', 'service accounts']}
        rows={accounts}
        columns={columns}
        rowKey={(account) => account.id}
        filterText={(account) =>
          `${account.name} ${account.id} ${account.enabled ? '' : 'disabled'}`
        }
        filterPlaceholder="Filter by name or ID"
        initialSort={{ column: 0, direction: 'ascending' }}
        empty={
          <EmptyState
            title="No service accounts yet"
            action={
              canManage && (
                <Button type="button" variant="quiet" onClick={() => setCreating(true)}>
                  <Icon name="plus" />
                  Create service account
                </Button>
              )
            }
          >
            {canManage
              ? 'For an app or a scheduled job calling the API and MCP server with a token.'
              : 'The project owners create them, for apps and scheduled jobs.'}
          </EmptyState>
        }
      />
      {canManage && (
        <CreateServiceAccountDialog
          project={project}
          open={creating}
          onOpenChange={setCreating}
          onCreated={(account) =>
            void navigate({
              to: '/p/$project/service-accounts/$account',
              params: { project, account: account.id },
              search: { created: true },
            })
          }
        />
      )}
    </>
  )
}
