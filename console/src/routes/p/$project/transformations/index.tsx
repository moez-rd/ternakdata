import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useCanManageProject } from '../../../../api/members'
import { transformationsQuery } from '../../../../api/transformations'
import { Icon } from '../../../../components/Icon'
import { PageHeader } from '../../../../components/PageHeader'
import { buttonStyles } from '../../../../lib/styles'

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
        <p className="text-muted">
          No transformations yet
          {canManage ? '.' : '. The project owners create them.'}
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Repository</th>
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
                  <code>{transformation.repository_url}</code> at{' '}
                  <code>{transformation.ref}</code>
                  {transformation.subdirectory && (
                    <>
                      , in <code>{transformation.subdirectory}</code>
                    </>
                  )}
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
