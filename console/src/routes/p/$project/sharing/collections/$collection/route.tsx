import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError } from '@/api/client'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { AddEndpointsDialog } from '@/features/sharing/AddEndpointsDialog'
import {
  collectionEndpointsQuery,
  collectionQuery,
  consumersQuery,
  endpointsQuery,
  protocolsQuery,
  useDeleteCollection,
} from '@/features/sharing/api'
import { doneSearch } from '@/lib/done'

// A collection: Endpoints, Consumers, and for owners Settings, each tab a route.
export const Route = createFileRoute('/p/$project/sharing/collections/$collection')({
  staticData: { template: true },
  validateSearch: doneSearch,
  loader: async ({ context: { queryClient }, params: { project, collection } }) => {
    try {
      await Promise.all([
        queryClient.ensureQueryData(collectionQuery(project, collection)),
        queryClient.ensureQueryData(collectionEndpointsQuery(project, collection)),
        queryClient.ensureQueryData(consumersQuery(project, collection)),
        queryClient.ensureQueryData(endpointsQuery(project)),
        queryClient.ensureQueryData(protocolsQuery),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: CollectionNotFound,
  component: CollectionPage,
})

function CollectionPage() {
  const { project, collection: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: collection } = useSuspenseQuery(collectionQuery(project, id))
  const { data: protocols } = useSuspenseQuery(protocolsQuery)
  const { data: endpoints } = useSuspenseQuery(collectionEndpointsQuery(project, id))
  const { data: consumers } = useSuspenseQuery(consumersQuery(project, id))
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const remove = useDeleteCollection(project, id)
  const [adding, setAdding] = useState(false)
  const enabledProtocols = protocols.filter((p) => collection.protocols.includes(p.kind))
  const params = { project, collection: id }

  return (
    <DetailPage
      kind="Collection"
      breadcrumb={[
        projectCrumb,
        { label: 'Data sharing', to: '/p/$project/sharing/collections', params: { project } },
        { label: collection.display_name },
      ]}
      title={collection.display_name}
      summary={
        <>
          {collection.description && <>{collection.description} · </>}
          {enabledProtocols.length > 0
            ? enabledProtocols.map((p) => p.title).join(', ')
            : 'No protocols enabled'}
        </>
      }
      action={
        canManage && (
          <Button type="button" onClick={() => setAdding(true)}>
            <Icon name="plus" />
            Add endpoints
          </Button>
        )
      }
      remove={
        canManage
          ? {
              noun: 'collection',
              name: collection.display_name,
              remove,
              onDeleted: () =>
                void navigate({ to: '/p/$project/sharing/collections', params: { project } }),
              children: (
                <p>
                  This deletes the collection: its consumers can no longer call its endpoints,
                  unless another collection gives them. The endpoints stay in the project.
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        {
          label: 'Endpoints',
          to: '/p/$project/sharing/collections/$collection',
          params,
          count: endpoints.length,
        },
        {
          label: 'Consumers',
          to: '/p/$project/sharing/collections/$collection/consumers',
          params,
          count: consumers.length,
        },
        ...(canManage
          ? [
              {
                label: 'Settings',
                to: '/p/$project/sharing/collections/$collection/settings' as const,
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
          Created collection <strong>{collection.display_name}</strong>.
        </Banner>
      )}
      <Outlet />
      {canManage && (
        <AddEndpointsDialog
          project={project}
          collection={collection}
          open={adding}
          onOpenChange={setAdding}
        />
      )}
    </DetailPage>
  )
}

function CollectionNotFound() {
  const { collection: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Collection</h1>
      <EmptyState title="Collection not found" className="m-8">
        There is no collection with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
