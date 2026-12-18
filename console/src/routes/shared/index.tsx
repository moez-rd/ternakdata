import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { SharedShare } from '@/api/client'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { sharedWithMeQuery } from '@/features/sharing/api'

interface SharedEndpointRow {
  project: string
  shareSlug: string
  shareName: string
  endpoint: SharedShare['endpoints'][number]
}

export const Route = createFileRoute('/shared/')({
  staticData: { template: true },
  loader: ({ context }) => context.queryClient.ensureQueryData(sharedWithMeQuery()),
  component: SharedPage,
})

function SharedPage() {
  const { data: shares } = useSuspenseQuery(sharedWithMeQuery())

  const rows: SharedEndpointRow[] = shares.flatMap((share) =>
    share.endpoints.map((endpoint) => ({
      project: share.project,
      shareSlug: share.slug,
      shareName: share.display_name,
      endpoint,
    })),
  )

  const columns: ListColumn<SharedEndpointRow>[] = [
    {
      header: 'Endpoint',
      rowHeader: true,
      width: '36%',
      sortValue: (row) => row.endpoint.display_name,
      cell: (row) => (
        <div>
          <Link
            to="/shared/$project/$share/$endpoint"
            params={{
              project: row.project,
              share: row.shareSlug,
              endpoint: row.endpoint.slug,
            }}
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
      header: 'Share',
      width: '22%',
      sortValue: (row) => row.shareName,
      cell: (row) => row.shareName,
    },
    {
      header: 'Project',
      width: '18%',
      sortValue: (row) => row.project,
      cell: (row) => <code>{row.project}</code>,
    },
    {
      header: 'Parameters',
      cell: (row) =>
        row.endpoint.parameters.length === 0 ? (
          <span className="text-muted">-</span>
        ) : (
          row.endpoint.parameters.map((parameter, index) => (
            <span key={parameter.name}>
              {index > 0 && ', '}
              <code>{parameter.name}</code>
            </span>
          ))
        ),
    },
  ]

  return (
    <ListPage
      breadcrumb={[{ label: 'Shared with me' }]}
      title="Shared with me"
      noun={['endpoint', 'endpoints']}
      rows={rows}
      columns={columns}
      rowKey={(row) => `${row.project}/${row.shareSlug}/${row.endpoint.slug}`}
      filterText={(row) =>
        `${row.endpoint.display_name} ${row.endpoint.slug} ${row.endpoint.description} ${row.shareName} ${row.shareSlug} ${row.project}`
      }
      filterPlaceholder="Filter by endpoint, share or project"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState title="Nothing shared with you">
          Shares given to you by project owners appear here.
        </EmptyState>
      }
    />
  )
}
