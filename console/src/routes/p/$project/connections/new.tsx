import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { ConnectionCreate } from '../../../../api/client'
import {
  EMPTY_REST_API_SETTINGS,
  EMPTY_SETTINGS,
  SECRET_LABELS,
  useCreateConnection,
} from '../../../../api/connections'
import { useCanManageProject } from '../../../../api/members'
import { Button } from '../../../../components/Button'
import { Card } from '../../../../components/Card'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { PageHeader } from '../../../../components/PageHeader'
import { PostgresFields } from '../../../../components/PostgresFields'
import { RestApiFields } from '../../../../components/RestApiFields'
import { SLUG_PATTERN, slugify } from '../../../../lib/slug'
import { buttonStyles } from '../../../../lib/styles'

export const Route = createFileRoute('/p/$project/connections/new')({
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
  const createConnection = useCreateConnection(projectSlug)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [kind, setKind] = useState<ConnectionCreate['kind']>('postgres')
  const [settings, setSettings] = useState(EMPTY_SETTINGS)
  const [apiSettings, setApiSettings] = useState(EMPTY_REST_API_SETTINGS)
  const [password, setPassword] = useState('')
  const [secret, setSecret] = useState('')
  const slug = editedSlug ?? slugify(displayName)
  const authType = apiSettings.auth?.type ?? 'none'

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const named = { slug, display_name: displayName }
    const body: ConnectionCreate =
      kind === 'postgres'
        ? { ...named, kind, settings, password }
        : { ...named, kind, settings: apiSettings, secret: authType === 'none' ? null : secret }
    createConnection.mutate(body, {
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
        <legend>Reads from</legend>
        <label className="flex-row items-center gap-2">
          <input
            type="radio"
            name="kind"
            checked={kind === 'postgres'}
            onChange={() => setKind('postgres')}
          />
          A PostgreSQL database
        </label>
        <label className="flex-row items-center gap-2">
          <input
            type="radio"
            name="kind"
            checked={kind === 'rest_api'}
            onChange={() => setKind('rest_api')}
          />
          A REST API that answers JSON
        </label>
      </fieldset>
      {kind === 'postgres' ? (
        <>
          <PostgresFields settings={settings} onChange={setSettings} />
          <SecretField label="Password" value={password} onChange={setPassword} />
        </>
      ) : (
        <>
          <RestApiFields settings={apiSettings} onChange={setApiSettings} />
          {authType !== 'none' && (
            <SecretField label={SECRET_LABELS[authType]} value={secret} onChange={setSecret} />
          )}
        </>
      )}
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

function SecretField(props: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label>
      {props.label}
      <input
        required
        type="password"
        autoComplete="new-password"
        maxLength={5000}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
      <small className="text-muted">
        Stored encrypted. It is never shown again; you can replace it later.
      </small>
    </label>
  )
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
