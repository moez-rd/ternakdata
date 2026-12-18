import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Share } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { useCanManageProject } from '@/features/projects/api'
import { protocolsQuery, sharesQuery } from '@/features/sharing/api'
import { CreateShareDialog } from '@/features/sharing/CreateShareDialog'

export const Route = createFileRoute('/p/$project/sharing/')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(sharesQuery(params.project)),
      context.queryClient.ensureQueryData(protocolsQuery),
    ]),
  component: SharesPage,
})

function SharesPage() {
  const { project } = Route.useParams()
  const { data: shares } = useSuspenseQuery(sharesQuery(project))
  const { data: protocols } = useSuspenseQuery(protocolsQuery)
  const canManage = useCanManageProject(project)
  const [creating, setCreating] = useState(false)
  const protocolTitle = (kind: string) => protocols.find((p) => p.kind === kind)?.title ?? kind

  const create = canManage ? (
    <Button type="button" onClick={() => setCreating(true)}>
      <Icon name="plus" />
      Create share
    </Button>
  ) : undefined

  const columns: ListColumn<Share>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '40%',
      sortValue: (share) => share.display_name,
      cell: (share) => (
        <div>
          <Link to="/p/$project/sharing/$share" params={{ project, share: share.slug }}>
            {share.display_name}
          </Link>
          {share.description && <div className="text-muted">{share.description}</div>}
        </div>
      ),
    },
    {
      header: 'Slug',
      width: '24%',
      sortValue: (share) => share.slug,
      cell: (share) => <code>{share.slug}</code>,
    },
    {
      header: 'Protocols',
      sortValue: (share) => share.protocols.map(protocolTitle).join(', '),
      cell: (share) =>
        share.protocols.length === 0 ? (
          <span className="text-muted">-</span>
        ) : (
          share.protocols.map(protocolTitle).join(', ')
        ),
    },
  ]

  return (
    <>
      <ListPage
        breadcrumb={[
          { label: project, to: '/p/$project', params: { project } },
          { label: 'Data sharing' },
        ]}
        title="Data sharing"
        action={create}
        noun={['share', 'shares']}
        rows={shares}
        columns={columns}
        rowKey={(share) => share.id}
        filterText={(share) =>
          `${share.display_name} ${share.slug} ${share.description} ${share.protocols.map(protocolTitle).join(' ')}`
        }
        filterPlaceholder="Filter by name, slug or protocol"
        initialSort={{ column: 0, direction: 'ascending' }}
        empty={
          <EmptyState
            title="No shares yet"
            action={
              canManage && (
                <Button type="button" variant="quiet" onClick={() => setCreating(true)}>
                  <Icon name="plus" />
                  Create share
                </Button>
              )
            }
          >
            {canManage
              ? 'A share gives query endpoints to people and service accounts outside the project.'
              : 'The project owners create them.'}
          </EmptyState>
        }
      />
      <CreateShareDialog project={project} open={creating} onOpenChange={setCreating} />
    </>
  )
}
