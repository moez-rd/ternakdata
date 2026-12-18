import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useCanManageProject } from '@/features/projects/api'
import { ingestionsQuery } from '@/features/ingestions/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/p/$project/ingestions/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(ingestionsQuery(params.project)),
  component: IngestionsPage,
})

function IngestionsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        title="Ingestions"
        action={
          canManage && (
            <Link to="/p/$project/ingestions/new" params={{ project: projectSlug }} className={buttonStyles()}>
              <Icon name="plus" />
              New ingestion
            </Link>
          )
        }
      />
      <p className="text-muted">
        An ingestion copies tables from a connection's database into a namespace of a catalog.
        Every member can run it; the owners decide what it copies.
      </p>
      {ingestions.length === 0 ? (
        <EmptyState
          title="No ingestions"
          action={
            canManage && (
              <Link to="/p/$project/ingestions/new" params={{ project: projectSlug }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New ingestion
              </Link>
            )
          }
        >
          {!canManage && 'The project owners create them.'}
        </EmptyState>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>From</th>
              <th>Into</th>
              <th>Tables</th>
            </tr>
          </thead>
          <tbody>
            {ingestions.map((ingestion) => (
              <tr key={ingestion.id}>
                <td>
                  <Link
                    to="/p/$project/ingestions/$ingestion"
                    params={{ project: projectSlug, ingestion: ingestion.slug }}
                  >
                    {ingestion.display_name}
                  </Link>
                </td>
                <td>
                  <code>{ingestion.connection}</code>
                </td>
                <td>
                  <code>
                    {ingestion.catalog}.{ingestion.namespace}
                  </code>
                </td>
                <td>{ingestion.tables.join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
