import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '../../../../api/catalogs'
import { useCanManageProject } from '../../../../api/members'
import { transformationsQuery, useCreateTransformation } from '../../../../api/transformations'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { RepositoryFields, type Repository } from '../../../../components/RepositoryFields'
import { SLUG_PATTERN, slugify } from '../../../../lib/slug'

export const Route = createFileRoute('/p/$project/transformations/')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(transformationsQuery(params.project)),
      // For the new transformation form.
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
    ]),
  component: TransformationsPage,
})

function TransformationsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: transformations } = useSuspenseQuery(transformationsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <p className="muted">
        A transformation is a dbt project in a Git repository. A run checks it out and runs{' '}
        <code>dbt build</code> on Spark: its models become tables and views in a catalog,
        from data in any catalog of the project. Every member can run it; the owners decide
        where it comes from and where it writes.
      </p>
      {transformations.length === 0 ? (
        <p className="muted">
          No transformations yet
          {canManage ? '; create the first one below.' : '. The project owners create them.'}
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
      {canManage && <CreateTransformationForm projectSlug={projectSlug} />}
    </>
  )
}

/** A SQL identifier, as the API accepts for namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function CreateTransformationForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))
  const activeCatalogs = catalogs.filter((catalog) => catalog.status === 'active')
  const createTransformation = useCreateTransformation(projectSlug)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [repository, setRepository] = useState<Repository>({
    repository_url: '',
    ref: 'main',
    subdirectory: '',
    git_username: '',
    git_token: '',
  })
  const [catalog, setCatalog] = useState(activeCatalogs[0]?.slug ?? '')
  const [namespace, setNamespace] = useState('analytics')
  const slug = editedSlug ?? slugify(displayName)

  if (activeCatalogs.length === 0) {
    return (
      <section className="card">
        <h2>New transformation</h2>
        <p className="notice">
          A transformation needs an active{' '}
          <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
            catalog
          </Link>{' '}
          to write to. Create one first.
        </p>
      </section>
    )
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createTransformation.mutate(
      {
        slug,
        display_name: displayName,
        repository_url: repository.repository_url,
        ref: repository.ref,
        subdirectory: repository.subdirectory,
        git_username: repository.git_username || null,
        git_token: repository.git_token || null,
        catalog,
        namespace,
      },
      {
        onSuccess: (transformation) =>
          navigate({
            to: '/p/$project/transformations/$transformation',
            params: { project: projectSlug, transformation: transformation.slug },
          }),
      },
    )
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>New transformation</h2>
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
          3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be
          changed later.
        </small>
      </label>
      <RepositoryFields value={repository} onChange={setRepository} />
      <label>
        Into catalog
        <select value={catalog} onChange={(event) => setCatalog(event.target.value)}>
          {activeCatalogs.map((c) => (
            <option key={c.slug} value={c.slug}>
              {c.display_name} ({c.slug})
            </option>
          ))}
        </select>
      </label>
      <label>
        Default namespace
        <input
          required
          pattern={IDENTIFIER_PATTERN}
          maxLength={63}
          value={namespace}
          onChange={(event) => setNamespace(event.target.value)}
        />
        <small className="muted">
          Models without a schema of their own land as{' '}
          <code>
            {catalog}.{namespace || 'namespace'}.model
          </code>
          ; a model with <code>schema: shop_mart</code> lands in{' '}
          <code>{catalog}.shop_mart</code>.
        </small>
      </label>
      <ErrorMessage error={createTransformation.error} />
      <button type="submit" disabled={createTransformation.isPending}>
        {createTransformation.isPending ? 'Saving…' : 'Create transformation'}
      </button>
    </form>
  )
}
