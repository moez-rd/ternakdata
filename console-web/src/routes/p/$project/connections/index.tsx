import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import {
  connectionsQuery,
  EMPTY_SETTINGS,
  useCreateConnection,
} from '../../../../api/connections'
import { useCanManageProject } from '../../../../api/members'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { PostgresFields } from '../../../../components/PostgresFields'
import { formatDatabase } from '../../../../lib/format'
import { SLUG_PATTERN, slugify } from '../../../../lib/slug'

export const Route = createFileRoute('/p/$project/connections/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(connectionsQuery(params.project)),
  component: ConnectionsPage,
})

function ConnectionsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: connections } = useSuspenseQuery(connectionsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <p className="muted">
        A connection is how to reach a database to copy data from. Pipelines use them.
      </p>
      {connections.length === 0 ? (
        <p className="muted">
          No connections yet
          {canManage ? '; add the first one below.' : '. The project owners add them.'}
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Slug</th>
              <th>Database</th>
              <th>User</th>
            </tr>
          </thead>
          <tbody>
            {connections.map((connection) => (
              <tr key={connection.id}>
                <td>
                  <Link
                    to="/p/$project/connections/$connection"
                    params={{ project: projectSlug, connection: connection.slug }}
                  >
                    {connection.display_name}
                  </Link>
                </td>
                <td>
                  <code>{connection.slug}</code>
                </td>
                <td>
                  <code>{formatDatabase(connection.settings)}</code>
                </td>
                <td>
                  <code>{connection.settings.user}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {canManage && <CreateConnectionForm projectSlug={projectSlug} />}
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
      <h2>New PostgreSQL connection</h2>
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
      <button type="submit" disabled={createConnection.isPending}>
        {createConnection.isPending ? 'Saving…' : 'Save connection'}
      </button>
    </form>
  )
}
