import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { ConnectionCreate, Connector } from '@/api/client'
import { useCreateConnection } from '@/features/connections/api'
import { connectorsQuery } from '@/features/connections/api'
import { useCanManageProject } from '@/features/projects/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { ConnectionFields } from '@/features/connections/ConnectionFields'
import { ErrorMessage } from '@/components/ErrorMessage'
import { PageHeader } from '@/components/PageHeader'
import { RadioGroup, RadioItem } from '@/components/ui/RadioGroup'
import { initial, type JsonSchema, type Values } from '@/lib/jsonSchema'
import { SLUG_PATTERN, slugify } from '@/lib/slug'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/connections/new')({
  loader: ({ context }) => context.queryClient.ensureQueryData(connectorsQuery),
  component: NewConnectionPage,
})

function NewConnectionPage() {
  const { project: projectSlug } = Route.useParams()
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/connections" params={{ project: projectSlug }}>
            Connections
          </Link>
        }
        title="New connection"
      />
      {canManage ? (
        <CreateConnectionForm projectSlug={projectSlug} />
      ) : (
        <p className="text-muted">Only the project owners add connections.</p>
      )}
    </>
  )
}

function CreateConnectionForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const createConnection = useCreateConnection(projectSlug)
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
          params: { project: projectSlug, connection: connection.slug },
        }),
    })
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
        <legend className="mb-2 font-medium">Reads from</legend>
        <RadioGroup value={kind} onValueChange={onKindChange}>
          {connectors.map((c) => (
            <RadioItem key={c.kind} value={c.kind}>
              {c.title}
            </RadioItem>
          ))}
        </RadioGroup>
      </fieldset>
      <ConnectionFields
        key={kind}
        connector={connector}
        settings={settings}
        onChange={setSettings}
        secret={secret}
        onSecretChange={setSecret}
        saved={null}
      />
      <ErrorMessage error={createConnection.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={createConnection.isPending}>
          {createConnection.isPending ? 'Saving…' : 'Save connection'}
        </Button>
        <CancelLink projectSlug={projectSlug} />
      </div>
    </Card>
  )
}

function newSettings(connector: Connector): Values {
  return initial(connector.settings_schema as JsonSchema) as Values
}

function CancelLink({ projectSlug }: { projectSlug: string }) {
  return (
    <Link
      to="/p/$project/connections"
      params={{ project: projectSlug }}
      className={buttonStyles('quiet')}
    >
      Cancel
    </Link>
  )
}
