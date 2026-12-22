import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Details } from '@/components/ui/Details'
import { catalogQuery, namespacesQuery, useRetryCatalog, volumesQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/catalog/$catalog/_tabs/')({
  component: CatalogOverview,
})

function CatalogOverview() {
  const { project, catalog: name } = Route.useParams()
  const { data: catalog } = useSuspenseQuery(catalogQuery(project, name))
  const canManage = useCanManageProject(project)
  const retry = useRetryCatalog(project, name)
  const active = catalog.status === 'active'
  // Read from the catalog server, so only once it holds the catalog.
  const namespaces = useQuery({ ...namespacesQuery(project, name, []), enabled: active })
  const volumes = useQuery({ ...volumesQuery(project, name), enabled: active })

  return (
    <>
      {!active && (
        <Banner tone={catalog.status === 'failed' ? 'fail' : 'info'} title="The catalog is not ready yet">
          {catalog.status_message && <p className="m-0">Last error: {catalog.status_message}</p>}
          {canManage && (
            <div className="mt-2">
              <Button type="button" disabled={retry.isPending} onClick={() => retry.mutate()}>
                {retry.isPending ? 'Retrying…' : 'Retry provisioning'}
              </Button>
              <ErrorMessage error={retry.error} />
            </div>
          )}
        </Banner>
      )}
      <Details>
        <dt>In queries</dt>
        <dd>
          <code>{catalog.sql_name}.namespace.table</code>
        </dd>
        <dt>Namespaces</dt>
        <dd>{active ? count(namespaces.data) : '-'}</dd>
        <dt>Volumes</dt>
        <dd>{active ? count(volumes.data) : '-'}</dd>
        <dt>Created</dt>
        <dd>{formatDateTime(catalog.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(catalog.updated_at)}</dd>
        <dt>Bucket</dt>
        <dd>
          <code>{catalog.bucket}</code>
        </dd>
        <dt>ID</dt>
        <dd>
          <code>{catalog.id}</code>
        </dd>
      </Details>
      <ErrorMessage error={namespaces.error ?? volumes.error} />
    </>
  )
}

/** How many there are, or an ellipsis while they are read. */
function count(items: unknown[] | undefined): string {
  return items ? items.length.toLocaleString() : '…'
}
