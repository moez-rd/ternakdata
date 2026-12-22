import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Endpoint } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { endpointsQuery } from '@/features/sharing/api'
import { CollectionLinks } from '@/features/sharing/CollectionLinks'
import { collectionNames } from '@/features/sharing/endpoints'
import { ParameterNames } from '@/features/sharing/ParameterNames'
import { loadSharing, useSharingTabs } from '@/features/sharing/useSharingTabs'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/sharing/endpoints/')({
  staticData: { template: true },
  loader: ({ context, params }) => loadSharing(context.queryClient, params.project),
  component: EndpointsPage,
})

function EndpointsPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const tabs = useSharingTabs(project)
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(project))
  const canManage = useCanManageProject(project)

  const create = (variant?: 'quiet') =>
    canManage ? (
      <Link
        to="/p/$project/sharing/endpoints/new"
        params={{ project }}
        className={buttonStyles(variant)}
      >
        <Icon name="plus" />
        Create endpoint
      </Link>
    ) : undefined

  const columns: ListColumn<Endpoint>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '40%',
      sortValue: (endpoint) => endpoint.display_name,
      cell: (endpoint) => (
        <div>
          <Link
            to="/p/$project/sharing/endpoints/$endpoint"
            params={{ project, endpoint: endpoint.id }}
          >
            {endpoint.display_name}
          </Link>
          {endpoint.description && (
            <div className="font-normal text-muted">{endpoint.description}</div>
          )}
        </div>
      ),
    },
    {
      header: 'Collections',
      width: '30%',
      sortValue: (endpoint) => collectionNames(endpoint.collections),
      cell: (endpoint) =>
        endpoint.collections.length === 0 ? (
          <span className="text-muted">-</span>
        ) : (
          <CollectionLinks project={project} collections={endpoint.collections} />
        ),
    },
    {
      header: 'Parameters',
      cell: (endpoint) => <ParameterNames parameters={endpoint.parameters} />,
    },
  ]

  return (
    <ListPage
      breadcrumb={[projectCrumb, { label: 'Data sharing' }]}
      title="Data sharing"
      tabs={tabs}
      action={create()}
      noun={['endpoint', 'endpoints']}
      rows={endpoints}
      columns={columns}
      rowKey={(endpoint) => endpoint.id}
      filterText={(endpoint) =>
        `${endpoint.display_name} ${endpoint.description} ${collectionNames(endpoint.collections)}`
      }
      filterPlaceholder="Filter by name or collection"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState title="No query endpoints yet" action={create('quiet')}>
          {canManage
            ? 'A query endpoint runs a fixed SELECT query with typed parameters.'
            : 'The project owners create them.'}
        </EmptyState>
      }
    />
  )
}
