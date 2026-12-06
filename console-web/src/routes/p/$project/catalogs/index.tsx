import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery, useCreateCatalog } from '../../../../api/catalogs'
import { useCanManageProject } from '../../../../api/members'
import { projectQuery } from '../../../../api/projects'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { StatusBadge } from '../../../../components/StatusBadge'
import { formatDateTime } from '../../../../lib/format'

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
      {catalogs.length === 0 ? (
        <p className="muted">
          No catalogs yet. A catalog holds namespaces and tables
          {canManage ? '; create the first one below.' : '. The project owners create them.'}
        </p>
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
      {canManage && <CreateCatalogForm projectSlug={projectSlug} />}
    </>
  )
}

/** Same rule as SLUG_PATTERN in the control plane: the slug is the catalog name in SQL. */
const SLUG_PATTERN = '[a-z][a-z0-9_]{1,39}'

/** Suggests a slug from the display name: "Sales Sandbox" becomes "sales_sandbox". */
function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^[^a-z]+/, '')
    .slice(0, 40)
    .replace(/_+$/, '')
}

function CreateCatalogForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const { data: project } = useSuspenseQuery(projectQuery(projectSlug))
  const createCatalog = useCreateCatalog(projectSlug)
  const [displayName, setDisplayName] = useState('')
  // null until the user edits the slug; until then it follows the display name.
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const slug = editedSlug ?? slugify(displayName)
  const ready = project.status === 'active'

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createCatalog.mutate(
      { slug, display_name: displayName },
      {
        onSuccess: (catalog) =>
          navigate({
            to: '/p/$project/catalogs/$catalog',
            params: { project: projectSlug, catalog: catalog.slug },
          }),
      },
    )
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>New catalog</h2>
      {!ready && (
        <p className="notice">
          Catalogs can be created once the project is active. See the project's{' '}
          <Link to="/p/$project" params={{ project: projectSlug }}>
            overview
          </Link>
          .
        </p>
      )}
      <fieldset disabled={!ready}>
        <label>
          Display name
          <input
            required
            maxLength={100}
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </label>
        <label>
          Slug
          <input
            required
            pattern={SLUG_PATTERN}
            value={slug}
            onChange={(event) => setEditedSlug(event.target.value)}
          />
          <small className="muted">
            The name in queries: <code>{slug || 'name'}.namespace.table</code>. 2 to 40
            lowercase letters, digits or underscores, starting with a letter. It cannot be
            changed later.
          </small>
        </label>
        <ErrorMessage error={createCatalog.error} />
        <button type="submit" disabled={createCatalog.isPending}>
          {createCatalog.isPending ? 'Creating…' : 'Create catalog'}
        </button>
      </fieldset>
    </form>
  )
}
