import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useCanManageProject } from '@/api/members'
import { ingestionsQuery } from '@/api/ingestions'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { buttonStyles } from '@/lib/styles'
import { sourceNames } from '@/lib/tables'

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
        <p className="text-muted">
          No ingestions yet
          {canManage ? '.' : '. The project owners create them.'}
        </p>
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
                  <code>
                    {ingestion.source.kind === 'postgres'
                      ? `${ingestion.connection}.${ingestion.source.db_schema}`
                      : ingestion.connection}
                  </code>
                </td>
                <td>
                  <code>
                    {ingestion.catalog}.{ingestion.namespace}
                  </code>
                </td>
                <td>{sourceNames(ingestion.source).join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
