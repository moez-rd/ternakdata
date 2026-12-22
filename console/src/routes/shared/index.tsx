import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { sharedWithMeQuery } from '@/features/sharing/api'
import {
  collectionNames,
  sharedEndpoints,
  type SharedEndpoint,
} from '@/features/sharing/endpoints'
import { ParameterNames } from '@/features/sharing/ParameterNames'

export const Route = createFileRoute('/shared/')({
  staticData: { template: true },
  loader: ({ context }) => context.queryClient.ensureQueryData(sharedWithMeQuery()),
  component: SharedPage,
})

function SharedPage() {
  const { data: collections } = useSuspenseQuery(sharedWithMeQuery())

  const columns: ListColumn<SharedEndpoint>[] = [
    {
      header: 'Endpoint',
      rowHeader: true,
      width: '36%',
      sortValue: (row) => row.endpoint.display_name,
      cell: (row) => (
        <div>
          <Link
            to="/shared/$project/$endpoint"
            params={{ project: row.project.id, endpoint: row.endpoint.id }}
          >
            {row.endpoint.display_name}
          </Link>
          {row.endpoint.description && (
            <div className="font-normal text-muted">{row.endpoint.description}</div>
          )}
        </div>
      ),
    },
    {
      header: 'Collections',
      width: '22%',
      sortValue: (row) => collectionNames(row.collections),
      cell: (row) => row.collections.map((c) => c.display_name).join(', '),
    },
    {
      header: 'Project',
      width: '18%',
      sortValue: (row) => row.project.display_name,
      cell: (row) => row.project.display_name,
    },
    {
      header: 'Parameters',
      cell: (row) => <ParameterNames parameters={row.endpoint.parameters} />,
    },
  ]

  return (
    <ListPage
      breadcrumb={[{ label: 'Shared with me' }]}
      title="Shared with me"
      noun={['endpoint', 'endpoints']}
      rows={sharedEndpoints(collections)}
      columns={columns}
      rowKey={(row) => row.endpoint.id}
      filterText={(row) =>
        `${row.endpoint.display_name} ${row.endpoint.description} ${collectionNames(row.collections)} ${row.project.display_name}`
      }
      filterPlaceholder="Filter by endpoint, collection or project"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState title="Nothing shared with you">
          The endpoints of the collections that project owners give you appear here.
        </EmptyState>
      }
    />
  )
}
