import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useCanManageProject } from '@/features/projects/api'
import { transformationsQuery } from '@/features/transformations/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/p/$project/transformations/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(transformationsQuery(params.project)),
  component: TransformationsPage,
})

function TransformationsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: transformations } = useSuspenseQuery(transformationsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        title="Transformations"
        action={
          canManage && (
            <Link to="/p/$project/transformations/new" params={{ project: projectSlug }} className={buttonStyles()}>
              <Icon name="plus" />
              New transformation
            </Link>
          )
        }
      />
      <p className="text-muted">
        A transformation is a dbt project in a Git repository. A run checks it out and runs{' '}
        <code>dbt build</code> on Spark: its models become tables and views in a catalog,
        from data in any catalog of the project. Every member can run it; the owners decide
        where it comes from and where it writes.
      </p>
      {transformations.length === 0 ? (
        <EmptyState
          title="No transformations"
          action={
            canManage && (
              <Link to="/p/$project/transformations/new" params={{ project: projectSlug }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New transformation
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
              <th>Code</th>
              <th>Into</th>
            </tr>
          </thead>
          <tbody>
            {transformations.map((transformation) => (
              <tr key={transformation.id}>
                <td>
                  <Link
                    to="/p/$project/transformations/$transformation"
                    params={{ project: projectSlug, transformation: transformation.slug }}
                  >
                    {transformation.display_name}
                  </Link>
                </td>
                <td>
                  {transformation.kind}, from <code>{transformation.code_location}</code>
                </td>
                <td>
                  <code>
                    {transformation.catalog}.{transformation.namespace}
                  </code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
