import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { useCreateCatalog } from '../../../../api/catalogs'
import { useCanManageProject } from '../../../../api/members'
import { projectQuery } from '../../../../api/projects'
import { Button } from '../../../../components/Button'
import { Card } from '../../../../components/Card'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { Notice } from '../../../../components/Notice'
import { PageHeader } from '../../../../components/PageHeader'
import { buttonStyles } from '../../../../lib/styles'

export const Route = createFileRoute('/p/$project/catalogs/new')({
  component: NewCatalogPage,
})

function NewCatalogPage() {
  const { project: projectSlug } = Route.useParams()
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
            Catalogs
          </Link>
        }
        title="New catalog"
      />
      {canManage ? (
        <CreateCatalogForm projectSlug={projectSlug} />
      ) : (
        <p className="text-muted">Only the project owners create catalogs.</p>
      )}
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
    <Card as="form" onSubmit={onSubmit}>
      {!ready && (
        <Notice>
          Catalogs can be created once the project is active. See the project's{' '}
          <Link to="/p/$project" params={{ project: projectSlug }}>
            overview
          </Link>
          .
        </Notice>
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
          <small className="text-muted">
            The name in queries: <code>{slug || 'name'}.namespace.table</code>. 2 to 40 lowercase
            letters, digits or underscores, starting with a letter. It cannot be changed later.
          </small>
        </label>
        <ErrorMessage error={createCatalog.error} />
      </fieldset>
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={!ready || createCatalog.isPending}>
          {createCatalog.isPending ? 'Creating…' : 'Create catalog'}
        </Button>
        <Link
          to="/p/$project/catalogs"
          params={{ project: projectSlug }}
          className={buttonStyles('quiet')}
        >
          Cancel
        </Link>
      </div>
    </Card>
  )
}
