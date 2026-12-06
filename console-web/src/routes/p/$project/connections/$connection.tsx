import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type Connection } from '../../../../api/client'
import {
  connectionQuery,
  useDeleteConnection,
  useRenameConnection,
  useSourceTables,
  useTestConnection,
  useUpdateConnection,
} from '../../../../api/connections'
import { useCanManageProject } from '../../../../api/members'
import { DeleteForm } from '../../../../components/DeleteForm'
import { DisplayNameForm } from '../../../../components/DisplayNameForm'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { PostgresFields } from '../../../../components/PostgresFields'
import { formatDatabase, formatDateTime } from '../../../../lib/format'

export const Route = createFileRoute('/p/$project/connections/$connection')({
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(
        connectionQuery(params.project, params.connection),
      )
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: ConnectionNotFound,
  component: ConnectionPage,
})

function ConnectionPage() {
  const { project: projectSlug, connection: slug } = Route.useParams()
  const { data: connection } = useSuspenseQuery(connectionQuery(projectSlug, slug))
  const navigate = useNavigate()
  const rename = useRenameConnection(projectSlug, slug)
  const remove = useDeleteConnection(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <section className="card">
        <h2>{connection.display_name}</h2>
        <dl className="details">
          <dt>Kind</dt>
          <dd>PostgreSQL</dd>
          <dt>Database</dt>
          <dd>
            <code>{formatDatabase(connection.settings)}</code>
          </dd>
          <dt>User</dt>
          <dd>
            <code>{connection.settings.user}</code>
          </dd>
          <dt>TLS</dt>
          <dd>
            <code>{connection.settings.sslmode}</code>
          </dd>
          <dt>Created</dt>
          <dd>{formatDateTime(connection.created_at)}</dd>
          <dt>Updated</dt>
          <dd>{formatDateTime(connection.updated_at)}</dd>
        </dl>
        {canManage ? (
          <TestButton projectSlug={projectSlug} slug={slug} />
        ) : (
          <p className="muted">Only the project owners can test this connection or browse it.</p>
        )}
      </section>
      {canManage && (
        <>
          <SourceTablesCard projectSlug={projectSlug} slug={slug} />
          <SettingsForm projectSlug={projectSlug} connection={connection} />
          <DisplayNameForm displayName={connection.display_name} rename={rename} />
          <DeleteForm
            noun="connection"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/connections', params: { project: projectSlug } })
            }
          >
            <p>
              This deletes the connection and its saved password. Pipelines that use it must be
              deleted, or changed to use another connection, first.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function TestButton({ projectSlug, slug }: { projectSlug: string; slug: string }) {
  const test = useTestConnection(projectSlug, slug)

  return (
    <div className="actions">
      <button type="button" disabled={test.isPending} onClick={() => test.mutate()}>
        {test.isPending ? 'Connecting…' : 'Test connection'}
      </button>
      {test.isSuccess && <span className="ok">Connected.</span>}
      <ErrorMessage error={test.error} />
    </div>
  )
}

/** The tables the connection's user may read in a schema, read live from the database. */
function SourceTablesCard({ projectSlug, slug }: { projectSlug: string; slug: string }) {
  const [schema, setSchema] = useState('public')
  // The schema to list: set when the form is sent, so typing does not query each letter.
  const [shown, setShown] = useState<string | null>(null)
  const tables = useSourceTables(projectSlug, slug, shown ?? schema, shown !== null)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setShown(schema)
    if (shown === schema) {
      void tables.refetch()
    }
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>Tables</h2>
      <div className="actions">
        <label className="inline">
          Schema
          <input
            required
            pattern="[A-Za-z_][A-Za-z0-9_]*"
            value={schema}
            onChange={(event) => setSchema(event.target.value)}
          />
        </label>
        <button type="submit" disabled={tables.isFetching}>
          {tables.isFetching ? 'Reading…' : 'Show tables'}
        </button>
      </div>
      <ErrorMessage error={tables.error} />
      {tables.data &&
        (tables.data.length === 0 ? (
          <p className="muted">
            No tables in <code>{shown}</code> that this user may read.
          </p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Table</th>
                <th>Columns</th>
                <th>Primary key</th>
              </tr>
            </thead>
            <tbody>
              {tables.data.map((table) => (
                <tr key={table.name}>
                  <td>
                    <code>{table.name}</code>
                  </td>
                  <td>
                    {table.columns.map((column, index) => (
                      <span key={column.name}>
                        {index > 0 && ', '}
                        <code>{column.name}</code> <span className="muted">{column.type}</span>
                      </span>
                    ))}
                  </td>
                  <td>
                    {table.primary_key.length > 0 ? (
                      <code>{table.primary_key.join(', ')}</code>
                    ) : (
                      <span className="muted">none</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
    </form>
  )
}

function SettingsForm({ projectSlug, connection }: { projectSlug: string; connection: Connection }) {
  const update = useUpdateConnection(projectSlug, connection.slug)
  const [settings, setSettings] = useState(connection.settings)
  const [password, setPassword] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { settings, ...(password ? { password } : {}) },
      { onSuccess: () => setPassword('') },
    )
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <PostgresFields settings={settings} onChange={setSettings} />
      <label>
        New password
        <input
          type="password"
          autoComplete="new-password"
          maxLength={1000}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <small className="muted">Leave empty to keep the saved one.</small>
      </label>
      <ErrorMessage error={update.error} />
      {update.isSuccess && !update.isPending && <p className="ok">Saved.</p>}
      <button type="submit" disabled={update.isPending}>
        {update.isPending ? 'Saving…' : 'Save settings'}
      </button>
    </form>
  )
}

function ConnectionNotFound() {
  const { project: projectSlug, connection: slug } = Route.useParams()

  return (
    <section className="card">
      <h2>Connection not found</h2>
      <p>
        There is no connection with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/connections" params={{ project: projectSlug }}>
        Back to connections
      </Link>
    </section>
  )
}
