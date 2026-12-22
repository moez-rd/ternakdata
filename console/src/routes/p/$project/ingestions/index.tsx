import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Ingestion } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { ingestionsQuery } from '@/features/ingestions/api'
import { IngestionFrom } from '@/features/ingestions/IngestionFrom'
import { sourceText, targetText } from '@/features/ingestions/targetText'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/ingestions/')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(ingestionsQuery(params.project)),
  component: IngestionsPage,
})

function IngestionsPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(project))
  const canManage = useCanManageProject(project)

  const create = canManage ? (
    <Link to="/p/$project/ingestions/new" params={{ project }} className={buttonStyles()}>
      <Icon name="plus" />
      Create ingestion
    </Link>
  ) : undefined

  const columns: ListColumn<Ingestion>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '24%',
      sortValue: (ingestion) => ingestion.display_name,
      cell: (ingestion) => (
        <Link to="/p/$project/ingestions/$ingestion" params={{ project, ingestion: ingestion.id }}>
          {ingestion.display_name}
        </Link>
      ),
    },
    {
      header: 'From',
      width: '18%',
      sortValue: sourceText,
      cell: (ingestion) => <IngestionFrom project={project} ingestion={ingestion} />,
    },
    {
      header: 'Into',
      width: '24%',
      sortValue: targetText,
      cell: (ingestion) => <code className="wrap-anywhere">{targetText(ingestion)}</code>,
    },
    {
      header: 'Tables',
      sortValue: (ingestion) => ingestion.tables.length,
      cell: (ingestion) =>
        ingestion.tables.length > 0 ? (
          ingestion.tables.join(', ')
        ) : (
          <span className="text-muted">-</span>
        ),
    },
  ]

  return (
    <ListPage
      breadcrumb={[projectCrumb, { label: 'Ingestions' }]}
      title="Ingestions"
      action={create}
      noun={['ingestion', 'ingestions']}
      rows={ingestions}
      columns={columns}
      rowKey={(ingestion) => ingestion.id}
      filterText={(ingestion) =>
        `${ingestion.display_name} ${sourceText(ingestion)} ${targetText(ingestion)} ${ingestion.tables.join(' ')}`
      }
      filterPlaceholder="Filter by name, source, target or table"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState
          title="No ingestions yet"
          action={
            canManage && (
              <Link to="/p/$project/ingestions/new" params={{ project }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                Create ingestion
              </Link>
            )
          }
        >
          {canManage
            ? 'An ingestion copies tables or resources from a connection into a namespace, or files into a volume.'
            : 'The project owners create them.'}
        </EmptyState>
      }
    />
  )
}
