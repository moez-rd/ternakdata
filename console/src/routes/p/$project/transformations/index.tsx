import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Transformation } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { transformationsQuery } from '@/features/transformations/api'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/transformations/')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(transformationsQuery(params.project)),
  component: TransformationsPage,
})

function TransformationsPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: transformations } = useSuspenseQuery(transformationsQuery(project))
  const canManage = useCanManageProject(project)

  const create = canManage ? (
    <Link to="/p/$project/transformations/new" params={{ project }} className={buttonStyles()}>
      <Icon name="plus" />
      Create transformation
    </Link>
  ) : undefined

  const columns: ListColumn<Transformation>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '26%',
      sortValue: (transformation) => transformation.display_name,
      cell: (transformation) => (
        <Link
          to="/p/$project/transformations/$transformation"
          params={{ project, transformation: transformation.id }}
        >
          {transformation.display_name}
        </Link>
      ),
    },
    {
      header: 'Kind',
      width: '14%',
      sortValue: (transformation) => transformation.kind,
      cell: (transformation) => transformation.kind,
    },
    {
      header: 'Code',
      width: '34%',
      sortValue: (transformation) => transformation.code_location,
      cell: (transformation) => <code>{transformation.code_location}</code>,
    },
    {
      header: 'Into',
      sortValue: (transformation) => `${transformation.catalog}.${transformation.namespace}`,
      cell: (transformation) => (
        <code>
          {transformation.catalog}.{transformation.namespace}
        </code>
      ),
    },
  ]

  return (
    <ListPage
      breadcrumb={[projectCrumb, { label: 'Transformations' }]}
      title="Transformations"
      action={create}
      noun={['transformation', 'transformations']}
      rows={transformations}
      columns={columns}
      rowKey={(transformation) => transformation.id}
      filterText={(transformation) =>
        `${transformation.display_name} ${transformation.kind} ${transformation.code_location} ${transformation.catalog}.${transformation.namespace}`
      }
      filterPlaceholder="Filter by name, code or target"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState
          title="No transformations yet"
          action={
            canManage && (
              <Link
                to="/p/$project/transformations/new"
                params={{ project }}
                className={buttonStyles('quiet')}
              >
                <Icon name="plus" />
                Create transformation
              </Link>
            )
          }
        >
          {canManage
            ? 'A transformation runs a dbt project or a Python file on Spark, writing Iceberg tables and views.'
            : 'The project owners create them.'}
        </EmptyState>
      }
    />
  )
}
