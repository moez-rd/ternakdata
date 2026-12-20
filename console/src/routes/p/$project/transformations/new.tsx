import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { TransformationCreate } from '@/api/client'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { RadioGroup, RadioItem } from '@/components/ui/RadioGroup'
import { Select } from '@/components/ui/Select'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import {
  codeSourcesQuery,
  transformationKindsQuery,
  useCreateTransformation,
} from '@/features/transformations/api'
import { acceptsMain, settingsToSave } from '@/features/transformations/kinds'
import { CodeFields, KindFields } from '@/features/transformations/TransformationFields'
import { newCode, newSettings } from '@/features/transformations/transformations'
import { SLUG_PATTERN, slugify } from '@/lib/slug'

export const Route = createFileRoute('/p/$project/transformations/new')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
      context.queryClient.ensureQueryData(transformationKindsQuery),
      context.queryClient.ensureQueryData(codeSourcesQuery),
    ]),
  component: NewTransformationPage,
})

function NewTransformationPage() {
  const { project } = Route.useParams()
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    { label: project, to: '/p/$project', params: { project } },
    { label: 'Transformations', to: '/p/$project/transformations', params: { project } },
    { label: 'Create' },
  ]

  if (!canManage) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create transformation" />
        <p className="m-0 text-muted">Only the project owners create transformations.</p>
      </div>
    )
  }

  return <CreateTransformationForm project={project} breadcrumb={breadcrumb} />
}

// What each kind of transformation runs.
const KIND_HINTS: Record<string, string> = {
  dbt: 'A dbt project: its models, built on a Spark of each run’s own.',
  python: 'A Python file, run with a Spark of each run’s own on the catalogs it names.',
  notebook:
    'A notebook, its cells run in order as a Python file is; each run keeps the executed notebook.',
}

// What each code source means for runs.
const SOURCE_HINTS: Record<string, string> = {
  git: 'A branch or tag of a Git repository: each run takes its latest commit.',
  workspace:
    "A folder of the project's shared workspace: runs take the version an owner published last.",
}

/** A SQL identifier, as the API accepts for namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function CreateTransformationForm({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const activeCatalogs = catalogs.filter((catalog) => catalog.status === 'active')
  const createTransformation = useCreateTransformation(project)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const { data: kinds } = useSuspenseQuery(transformationKindsQuery)
  const { data: sources } = useSuspenseQuery(codeSourcesQuery)
  const [kindName, setKindName] = useState(kinds[0].kind)
  const kind = kinds.find((k) => k.kind === kindName) ?? kinds[0]
  const [sourceKind, setSourceKind] = useState(sources[0].kind)
  const source = sources.find((s) => s.kind === sourceKind) ?? sources[0]
  const [settings, setSettings] = useState(() => newSettings(kind))
  const [code, setCode] = useState(() => newCode(source))
  const [secret, setSecret] = useState('')
  const [catalog, setCatalog] = useState(activeCatalogs[0]?.slug ?? '')
  const [namespace, setNamespace] = useState('analytics')
  const slug = editedSlug ?? slugify(displayName)

  if (activeCatalogs.length === 0) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create transformation" />
        <Banner tone="info" className="mb-0">
          A transformation needs an active{' '}
          <Link to="/p/$project/catalog" params={{ project }}>
            catalog
          </Link>{' '}
          to write to. Create one first.
        </Banner>
      </div>
    )
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createTransformation.mutate(
      {
        slug,
        display_name: displayName,
        kind: kind.kind,
        settings: settingsToSave(kind.kind, settings, code, catalog),
        code,
        code_secret: source.secret ? secret || null : null,
        catalog,
        namespace,
      } as TransformationCreate,
      {
        onSuccess: (transformation) =>
          navigate({
            to: '/p/$project/transformations/$transformation',
            params: { project, transformation: transformation.slug },
            search: { created: true },
          }),
      },
    )
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create transformation"
      submitLabel={createTransformation.isPending ? 'Creating…' : 'Create transformation'}
      pending={createTransformation.isPending}
      error={createTransformation.error}
      cancel={{ to: '/p/$project/transformations', params: { project } }}
      onSubmit={onSubmit}
    >
      <FormSection title="General">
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
            3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be
            changed later.
          </small>
        </label>
      </FormSection>
      <FormSection title="Kind">
        <RadioGroup
          value={kind.kind}
          onValueChange={(next) => {
            setKindName(next)
            setSettings(newSettings(kinds.find((k) => k.kind === next) ?? kinds[0]))
            // A main file the new kind cannot run is picked again.
            if (typeof code.main === 'string' && code.main && !acceptsMain(next, code.main)) {
              setCode({ ...code, main: '' })
            }
          }}
        >
          {kinds.map((k) => (
            <RadioItem key={k.kind} value={k.kind}>
              {k.title}
              <small className="block font-normal text-muted">{KIND_HINTS[k.kind]}</small>
            </RadioItem>
          ))}
        </RadioGroup>
      </FormSection>
      <FormSection title="Code">
        <RadioGroup
          value={sourceKind}
          onValueChange={(next) => {
            setSourceKind(next)
            setCode(newCode(sources.find((s) => s.kind === next) ?? sources[0]))
          }}
        >
          {sources.map((s) => (
            <RadioItem key={s.kind} value={s.kind}>
              {s.title}
              <small className="block font-normal text-muted">{SOURCE_HINTS[s.kind]}</small>
            </RadioItem>
          ))}
        </RadioGroup>
        <CodeFields
          project={project}
          kind={kind.kind}
          source={source}
          code={code}
          onChange={setCode}
          secret={secret}
          onSecretChange={setSecret}
          savedSecret={false}
        />
      </FormSection>
      <FormSection title={kind.title}>
        <KindFields
          project={project}
          kind={kind}
          settings={settings}
          onChange={setSettings}
          catalog={catalog}
          workspace={source.kind === 'workspace'}
        />
      </FormSection>
      <FormSection title="Target">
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
          {kind.kind === 'dbt' ? (
            <small className="text-muted">
              Models without a schema of their own land as{' '}
              <code>
                {catalog}.{namespace || 'namespace'}.model
              </code>
              ; a model with <code>schema: shop_mart</code> lands in{' '}
              <code>{catalog}.shop_mart</code>.
            </small>
          ) : (
            <small className="text-muted">
              A table named without a catalog and namespace, as <code>spark.table(&quot;orders&quot;)</code>,
              is <code>{catalog}.{namespace || 'namespace'}.orders</code>.
            </small>
          )}
        </label>
      </FormSection>
    </FormPage>
  )
}
