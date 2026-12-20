import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { Details } from '@/components/ui/Details'
import { can, connectionQuery, readsSource, useConnector } from '@/features/connections/api'
import { ConnectionDetails } from '@/features/connections/ConnectionFields'
import { ObjectBrowser } from '@/features/connections/ObjectPicker'
import { useCanManageProject } from '@/features/projects/api'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/connections/$connection/')({
  component: ConnectionOverview,
})

function ConnectionOverview() {
  const { project, connection: slug } = Route.useParams()
  const { data: connection } = useSuspenseQuery(connectionQuery(project, slug))
  const connector = useConnector(connection.kind)
  const canManage = useCanManageProject(project)

  return (
    <>
      <Details>
        <dt>Slug</dt>
        <dd>
          <code>{connection.slug}</code>
        </dd>
        <ConnectionDetails connector={connector} settings={connection.settings} />
        <dt>Created</dt>
        <dd>{formatDateTime(connection.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(connection.updated_at)}</dd>
      </Details>
      {canManage ? (
        readsSource(connector) &&
        can(connector, 'list_objects') && (
          <ObjectBrowser projectSlug={project} connection={slug} connector={connector} />
        )
      ) : (
        <p className="m-0 text-muted">
          Only the project owners can check this connection or browse it.
        </p>
      )}
    </>
  )
}
