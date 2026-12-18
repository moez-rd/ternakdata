import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import {
  catalogQuery,
  useDeleteCatalog,
  useRenameCatalog,
  useRetryCatalog,
} from '@/features/catalogs/api'
import { ApiError } from '@/api/client'
import { useCanManageProject } from '@/features/projects/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { CatalogTree } from '@/features/catalogs/CatalogTree'
import { DeleteForm } from '@/components/DeleteForm'
import { Details } from '@/components/ui/Details'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { NewVolumeForm } from '@/features/catalogs/NewVolumeForm'
import { Banner } from '@/components/ui/Banner'
import { StatusBadge } from '@/components/StatusBadge'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/catalogs/$catalog/')({
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(catalogQuery(params.project, params.catalog))
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: CatalogNotFound,
  component: CatalogPage,
})

function CatalogPage() {
  const { project: projectSlug, catalog: slug } = Route.useParams()
  const { data: catalog } = useSuspenseQuery(catalogQuery(projectSlug, slug))
  const navigate = useNavigate()
  const retry = useRetryCatalog(projectSlug, slug)
  const rename = useRenameCatalog(projectSlug, slug)
  const remove = useDeleteCatalog(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <Card>
        <h2>
          {catalog.display_name} <StatusBadge status={catalog.status} />
        </h2>
        {catalog.status !== 'active' && (
          <Banner tone="warn">
            <p>
              This catalog is not ready yet.
              {catalog.status_message && <> Last error: {catalog.status_message}</>}
            </p>
            {canManage && (
              <>
                <Button type="button" disabled={retry.isPending} onClick={() => retry.mutate()}>
                  {retry.isPending ? 'Retrying…' : 'Retry provisioning'}
                </Button>
                <ErrorMessage error={retry.error} />
              </>
            )}
          </Banner>
        )}
        <Details>
          <dt>In queries</dt>
          <dd>
            <code>{catalog.slug}.namespace.table</code>
          </dd>
          <dt>Bucket</dt>
          <dd>
            <code>{catalog.bucket}</code>
          </dd>
          <dt>ID</dt>
          <dd>
            <code>{catalog.id}</code>
          </dd>
          <dt>Created</dt>
          <dd>{formatDateTime(catalog.created_at)}</dd>
          <dt>Updated</dt>
          <dd>{formatDateTime(catalog.updated_at)}</dd>
        </Details>
      </Card>
      {catalog.status === 'active' && (
        <Card>
          <h2>Tables and volumes</h2>
          <CatalogTree projectSlug={projectSlug} catalog={slug} />
        </Card>
      )}
      {canManage && catalog.status === 'active' && (
        <NewVolumeForm projectSlug={projectSlug} catalog={slug} />
      )}
      {canManage && (
        <>
          <DisplayNameForm displayName={catalog.display_name} rename={rename} />
          <DeleteForm
            noun="catalog"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/catalogs', params: { project: projectSlug } })
            }
          >
            <p>
              This deletes the catalog on the catalog server (Lakekeeper) and its bucket, with
              every file in it, its volumes' too. It cannot be undone. The catalog server refuses
              while the catalog still holds namespaces or tables.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function CatalogNotFound() {
  const { project: projectSlug, catalog: slug } = Route.useParams()

  return (
    <Card>
      <h2>Catalog not found</h2>
      <p>
        There is no catalog with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
        Back to catalogs
      </Link>
    </Card>
  )
}
