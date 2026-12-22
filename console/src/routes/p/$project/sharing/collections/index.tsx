import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Collection } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { collectionsQuery, endpointsQuery, protocolsQuery } from '@/features/sharing/api'
import { CreateCollectionDialog } from '@/features/sharing/CreateCollectionDialog'
import { loadSharing, useSharingTabs } from '@/features/sharing/useSharingTabs'

export const Route = createFileRoute('/p/$project/sharing/collections/')({
  staticData: { template: true },
  loader: ({ context, params }) => loadSharing(context.queryClient, params.project),
  component: CollectionsPage,
})

function CollectionsPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const tabs = useSharingTabs(project)
  const { data: collections } = useSuspenseQuery(collectionsQuery(project))
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(project))
  const { data: protocols } = useSuspenseQuery(protocolsQuery)
  const canManage = useCanManageProject(project)
  const [creating, setCreating] = useState(false)
  const held = ({ id }: Collection) =>
    endpoints.filter((endpoint) => endpoint.collections.some((c) => c.id === id)).length
  const protocolTitles = (collection: Collection) =>
    collection.protocols
      .map((kind) => protocols.find((p) => p.kind === kind)?.title ?? kind)
      .join(', ')

  const create = (variant?: 'quiet') =>
    canManage ? (
      <Button type="button" variant={variant} onClick={() => setCreating(true)}>
        <Icon name="plus" />
        Create collection
      </Button>
    ) : undefined

  const columns: ListColumn<Collection>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '40%',
      sortValue: (collection) => collection.display_name,
      cell: (collection) => (
        <div>
          <Link
            to="/p/$project/sharing/collections/$collection"
            params={{ project, collection: collection.id }}
          >
            {collection.display_name}
          </Link>
          {collection.description && (
            <div className="font-normal text-muted">{collection.description}</div>
          )}
        </div>
      ),
    },
    {
      header: 'Endpoints',
      width: '30%',
      sortValue: held,
      cell: (collection) => <span className="tabular-nums">{held(collection)}</span>,
    },
    {
      header: 'Protocols',
      sortValue: protocolTitles,
      cell: (collection) => protocolTitles(collection) || <span className="text-muted">-</span>,
    },
  ]

  return (
    <>
      <ListPage
        breadcrumb={[projectCrumb, { label: 'Data sharing' }]}
        title="Data sharing"
        tabs={tabs}
        action={create()}
        noun={['collection', 'collections']}
        rows={collections}
        columns={columns}
        rowKey={(collection) => collection.id}
        filterText={(collection) =>
          `${collection.display_name} ${collection.description} ${protocolTitles(collection)}`
        }
        filterPlaceholder="Filter by name or protocol"
        initialSort={{ column: 0, direction: 'ascending' }}
        empty={
          <EmptyState title="No collections yet" action={create('quiet')}>
            {canManage
              ? 'A collection gives query endpoints to people and service accounts outside the project.'
              : 'The project owners create them.'}
          </EmptyState>
        }
      />
      <CreateCollectionDialog project={project} open={creating} onOpenChange={setCreating} />
    </>
  )
}
