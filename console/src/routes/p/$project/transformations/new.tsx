import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import type { TransformationCreate } from '@/api/client'
import { codeSourcesQuery, transformationKindsQuery } from '@/features/transformations/api'
import { useCreateTransformation } from '@/features/transformations/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { CodeFields, KindFields } from '@/features/transformations/TransformationFields'
import { PageHeader } from '@/components/PageHeader'
import { Select } from '@/components/ui/Select'
import { SLUG_PATTERN, slugify } from '@/lib/slug'
import { newCode, newSettings } from '@/features/transformations/transformations'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/transformations/new')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
      context.queryClient.ensureQueryData(transformationKindsQuery),
      context.queryClient.ensureQueryData(codeSourcesQuery),
    ]),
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
  // One kind and one code source so far: the first of each, until there is a choice.
  const { data: kinds } = useSuspenseQuery(transformationKindsQuery)
  const { data: sources } = useSuspenseQuery(codeSourcesQuery)
  const kind = kinds[0]
  const source = sources[0]
  const [settings, setSettings] = useState(() => newSettings(kind))
  const [code, setCode] = useState(() => newCode(source))
  const [secret, setSecret] = useState('')
  const [catalog, setCatalog] = useState(activeCatalogs[0]?.slug ?? '')
  const [namespace, setNamespace] = useState('analytics')
  const slug = editedSlug ?? slugify(displayName)

  if (activeCatalogs.length === 0) {
    return (
      <Card>
        <Banner tone="info" className="mb-0">
          A transformation needs an active{' '}
          <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
            catalog
          </Link>{' '}
          to write to. Create one first.
        </Banner>
      </Card>
    )
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createTransformation.mutate(
      {
        slug,
        display_name: displayName,
        kind: kind.kind,
        settings,
        code,
        code_secret: secret || null,
        catalog,
        namespace,
      } as TransformationCreate,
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
      <fieldset>
        <legend className="mb-2 font-medium">Code: {source.title}</legend>
        <CodeFields
          source={source}
          code={code}
          onChange={setCode}
          secret={secret}
          onSecretChange={setSecret}
          savedSecret={false}
        />
      </fieldset>
      <fieldset>
        <legend className="mb-2 font-medium">{kind.title}</legend>
        <KindFields kind={kind} settings={settings} onChange={setSettings} />
      </fieldset>
      <label>
        Into catalog
        <Select
          value={catalog}
          onValueChange={setCatalog}
          options={activeCatalogs.map((c) => ({
            value: c.slug,
            label: `${c.display_name} (${c.slug})`,
          }))}
        />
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
