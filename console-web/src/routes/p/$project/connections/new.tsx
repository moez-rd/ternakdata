import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { EMPTY_SETTINGS, useCreateConnection } from '../../../../api/connections'
import { useCanManageProject } from '../../../../api/members'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { PageHeader } from '../../../../components/PageHeader'
import { PostgresFields } from '../../../../components/PostgresFields'
import { SLUG_PATTERN, slugify } from '../../../../lib/slug'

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
        title="New PostgreSQL connection"
      />
      {canManage ? (
        <CreateConnectionForm projectSlug={projectSlug} />
      ) : (
        <p className="muted">Only the project owners add connections.</p>
      )}
    </>
  )
}

function CreateConnectionForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const createConnection = useCreateConnection(projectSlug)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [settings, setSettings] = useState(EMPTY_SETTINGS)
  const [password, setPassword] = useState('')
  const slug = editedSlug ?? slugify(displayName)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createConnection.mutate(
      { slug, display_name: displayName, kind: 'postgres', settings, password },
      {
        onSuccess: (connection) =>
          navigate({
            to: '/p/$project/connections/$connection',
            params: { project: projectSlug, connection: connection.slug },
          }),
      },
    )
  }

  return (
    <form className="card" onSubmit={onSubmit}>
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
          3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be changed
          later.
        </small>
      </label>
      <PostgresFields settings={settings} onChange={setSettings} />
      <label>
        Password
        <input
          required
          type="password"
          autoComplete="new-password"
          maxLength={1000}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <small className="muted">
          Stored encrypted. It is never shown again; you can replace it later.
        </small>
      </label>
      <ErrorMessage error={createConnection.error} />
      <div className="actions">
        <button type="submit" disabled={createConnection.isPending}>
          {createConnection.isPending ? 'Saving…' : 'Save connection'}
        </button>
        <CancelLink projectSlug={projectSlug} />
      </div>
    </form>
  )
}

function CancelLink({ projectSlug }: { projectSlug: string }) {
  return (
    <Link
      to="/p/$project/connections"
      params={{ project: projectSlug }}
      className="button button-quiet"
    >
      Cancel
    </Link>
  )
}
