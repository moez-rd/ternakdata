import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '../../../../api/catalogs'
import { useCanManageProject } from '../../../../api/members'
import { useCreateTransformation } from '../../../../api/transformations'
import { Button } from '../../../../components/Button'
import { Card } from '../../../../components/Card'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { Notice } from '../../../../components/Notice'
import { PageHeader } from '../../../../components/PageHeader'
import { RepositoryFields, type Repository } from '../../../../components/RepositoryFields'
import { SLUG_PATTERN, slugify } from '../../../../lib/slug'
import { buttonStyles } from '../../../../lib/styles'

export const Route = createFileRoute('/p/$project/transformations/new')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(catalogsQuery(params.project)),
  component: NewTransformationPage,
})

function NewTransformationPage() {
  const { project: projectSlug } = Route.useParams()
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/transformations" params={{ project: projectSlug }}>
            Transformations
          </Link>
        }
        title="New transformation"
      />
      {canManage ? (
        <CreateTransformationForm projectSlug={projectSlug} />
      ) : (
        <p className="text-muted">Only the project owners create transformations.</p>
      )}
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
      <Card>
        <Notice className="mb-0">
          A transformation needs an active{' '}
          <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
            catalog
          </Link>{' '}
          to write to. Create one first.
        </Notice>
      </Card>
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
    <Card as="form" onSubmit={onSubmit}>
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
          3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be changed
          later.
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
        <small className="text-muted">
          Models without a schema of their own land as{' '}
          <code>
            {catalog}.{namespace || 'namespace'}.model
          </code>
          ; a model with <code>schema: shop_mart</code> lands in <code>{catalog}.shop_mart</code>.
        </small>
      </label>
      <ErrorMessage error={createTransformation.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={createTransformation.isPending}>
          {createTransformation.isPending ? 'Saving…' : 'Create transformation'}
        </Button>
        <CancelLink projectSlug={projectSlug} />
      </div>
    </Card>
  )
}

function CancelLink({ projectSlug }: { projectSlug: string }) {
  return (
    <Link
      to="/p/$project/transformations"
      params={{ project: projectSlug }}
      className={buttonStyles('quiet')}
    >
      Cancel
    </Link>
  )
}
