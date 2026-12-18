import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { StatusBadge } from '@/components/StatusBadge'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/p/$project/catalogs/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(catalogsQuery(params.project)),
  component: CatalogsPage,
})

function CatalogsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        title="Catalogs"
        action={
          canManage && (
            <Link to="/p/$project/catalogs/new" params={{ project: projectSlug }} className={buttonStyles()}>
              <Icon name="plus" />
              New catalog
            </Link>
          )
        }
      />
      {catalogs.length === 0 ? (
        <EmptyState
          title="No catalogs"
          action={
            canManage && (
              <Link to="/p/$project/catalogs/new" params={{ project: projectSlug }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New catalog
              </Link>
            )
          }
        >
          A catalog holds namespaces and tables.{!canManage && ' The project owners create them.'}
        </EmptyState>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Slug</th>
              <th>Status</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {catalogs.map((catalog) => (
              <tr key={catalog.id}>
                <td>
                  <Link
                    to="/p/$project/catalogs/$catalog"
                    params={{ project: projectSlug, catalog: catalog.slug }}
                  >
                    {catalog.display_name}
                  </Link>
                </td>
                <td>
                  <code>{catalog.slug}</code>
                </td>
                <td>
                  <StatusBadge status={catalog.status} />
                </td>
                <td>{formatDateTime(catalog.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
