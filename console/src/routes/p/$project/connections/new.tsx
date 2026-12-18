import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { ConnectionCreate, Connector } from '@/api/client'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { RadioGroup, RadioItem } from '@/components/ui/RadioGroup'
import { connectorsQuery, useCreateConnection } from '@/features/connections/api'
import { ConnectionFields } from '@/features/connections/ConnectionFields'
import { useCanManageProject } from '@/features/projects/api'
import { initial, type JsonSchema, type Values } from '@/lib/jsonSchema'
import { SLUG_PATTERN, slugify } from '@/lib/slug'

export const Route = createFileRoute('/p/$project/connections/new')({
  staticData: { template: true },
  loader: ({ context }) => context.queryClient.ensureQueryData(connectorsQuery),
  component: NewConnectionPage,
})

function NewConnectionPage() {
  const { project } = Route.useParams()
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    { label: project, to: '/p/$project', params: { project } },
    { label: 'Connections', to: '/p/$project/connections', params: { project } },
    { label: 'Create' },
  ]

  if (!canManage) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create connection" />
        <p className="m-0 text-muted">Only the project owners create connections.</p>
      </div>
    )
  }

  return <CreateConnectionForm project={project} breadcrumb={breadcrumb} />
}

function CreateConnectionForm({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const createConnection = useCreateConnection(project)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [kind, setKind] = useState(connectors[0].kind)
  const connector = connectors.find((c) => c.kind === kind) ?? connectors[0]
  const [settings, setSettings] = useState(() => newSettings(connector))
  const [secret, setSecret] = useState('')
  const slug = editedSlug ?? slugify(displayName)

  function onKindChange(next: string) {
    setKind(next)
    setSettings(newSettings(connectors.find((c) => c.kind === next) ?? connector))
    setSecret('')
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const body = { slug, display_name: displayName, kind, settings, secret: secret || null }
    createConnection.mutate(body as ConnectionCreate, {
      onSuccess: (connection) =>
        navigate({
          to: '/p/$project/connections/$connection',
          params: { project, connection: connection.slug },
          search: { created: true },
        }),
    })
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create connection"
      submitLabel={createConnection.isPending ? 'Creating…' : 'Create connection'}
      pending={createConnection.isPending}
      error={createConnection.error}
      cancel={{ to: '/p/$project/connections', params: { project } }}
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
        <fieldset>
          <legend className="mb-2 font-medium">Reads from</legend>
          <RadioGroup value={kind} onValueChange={onKindChange}>
            {connectors.map((c) => (
              <RadioItem key={c.kind} value={c.kind}>
                {c.title}
              </RadioItem>
            ))}
          </RadioGroup>
        </fieldset>
      </FormSection>
      <FormSection title={connector.title}>
        <ConnectionFields
          key={kind}
          connector={connector}
          settings={settings}
          onChange={setSettings}
          secret={secret}
          onSecretChange={setSecret}
          saved={null}
        />
      </FormSection>
    </FormPage>
  )
}

function newSettings(connector: Connector): Values {
  return initial(connector.settings_schema as JsonSchema) as Values
}
