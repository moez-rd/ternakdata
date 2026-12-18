import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useCanManageProject } from '@/features/projects/api'
import { protocolsQuery, sharesQuery } from '@/features/sharing/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/p/$project/sharing/')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(sharesQuery(params.project)),
      context.queryClient.ensureQueryData(protocolsQuery),
    ]),
  component: SharesPage,
})

function SharesPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: shares } = useSuspenseQuery(sharesQuery(projectSlug))
  const { data: protocols } = useSuspenseQuery(protocolsQuery)
  const canManage = useCanManageProject(projectSlug)
  const title = (kind: string) => protocols.find((p) => p.kind === kind)?.title ?? kind

  return (
    <>
      <PageHeader
        title="Data sharing"
        action={
          canManage && (
            <Link
              to="/p/$project/sharing/new"
              params={{ project: projectSlug }}
              className={buttonStyles()}
            >
              <Icon name="plus" />
              New share
            </Link>
          )
        }
      />
      <p className="text-muted">
        A share gives data of this project to people and apps outside it, its consumers. It holds
        query endpoints: fixed queries with parameters, read over the protocols the share enables.
        Every member can read the project&apos;s shares; the owners define them and choose their
        consumers. Consumers see only the shares given to them.
      </p>
      {shares.length === 0 ? (
        <EmptyState
          title="No shares"
          action={
            canManage && (
              <Link to="/p/$project/sharing/new" params={{ project: projectSlug }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New share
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
              <th>Protocols</th>
            </tr>
          </thead>
          <tbody>
            {shares.map((share) => (
              <tr key={share.id}>
                <td>
                  <Link
                    to="/p/$project/sharing/$share"
                    params={{ project: projectSlug, share: share.slug }}
                  >
                    {share.display_name}
                  </Link>
                  {share.description && <div className="text-muted">{share.description}</div>}
                </td>
                <td>
                  {share.protocols.length === 0 ? (
                    <span className="text-muted">none</span>
                  ) : (
                    share.protocols.map(title).join(', ')
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
