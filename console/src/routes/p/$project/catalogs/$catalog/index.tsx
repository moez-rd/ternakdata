import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import {
  catalogQuery,
  useDeleteCatalog,
  useRenameCatalog,
  useRetryCatalog,
} from '../../../../../api/catalogs'
import { ApiError } from '../../../../../api/client'
import { useCanManageProject } from '../../../../../api/members'
import { DeleteForm } from '../../../../../components/DeleteForm'
import { DisplayNameForm } from '../../../../../components/DisplayNameForm'
import { ErrorMessage } from '../../../../../components/ErrorMessage'
import { CatalogTree } from '../../../../../components/CatalogTree'
import { StatusBadge } from '../../../../../components/StatusBadge'
import { formatDateTime } from '../../../../../lib/format'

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
      <section className="card">
        <h2>
          {catalog.display_name} <StatusBadge status={catalog.status} />
        </h2>
        {catalog.status !== 'active' && (
          <div className="notice">
            <p>
              This catalog is not ready yet.
              {catalog.status_message && <> Last error: {catalog.status_message}</>}
            </p>
            {canManage && (
              <>
                <button type="button" disabled={retry.isPending} onClick={() => retry.mutate()}>
                  {retry.isPending ? 'Retrying…' : 'Retry provisioning'}
                </button>
                <ErrorMessage error={retry.error} />
              </>
            )}
          </div>
        )}
        <dl className="details">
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
        </dl>
      </section>
      {catalog.status === 'active' && (
        <section className="card">
          <h2>Tables</h2>
          <CatalogTree projectSlug={projectSlug} catalog={slug} />
        </section>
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
              every file in it. It cannot be undone. The catalog server refuses while the catalog
              still holds namespaces or tables.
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
    <section className="card">
      <h2>Catalog not found</h2>
      <p>
        There is no catalog with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
        Back to catalogs
      </Link>
    </section>
  )
}
