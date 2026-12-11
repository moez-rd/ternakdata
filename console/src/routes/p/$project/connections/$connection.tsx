import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type PostgresSettings, type RestApiSettings } from '@/api/client'
import {
  connectionQuery,
  SECRET_LABELS,
  useDeleteConnection,
  useRenameConnection,
  useSourceTables,
  useTestConnection,
  useUpdateConnection,
} from '@/api/connections'
import { useCanManageProject } from '@/api/members'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { DeleteForm } from '@/components/DeleteForm'
import { Details } from '@/components/ui/Details'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { PostgresFields } from '@/components/PostgresFields'
import { RestApiFields } from '@/components/RestApiFields'
import { formatDatabase, formatDateTime } from '@/lib/format'
import { toast } from '@/lib/toast'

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
      <Card>
        <h2>{connection.display_name}</h2>
        <Details>
          {connection.kind === 'postgres' ? (
            <PostgresDetails settings={connection.settings} />
          ) : (
            <RestApiDetails settings={connection.settings} />
          )}
          <dt>Created</dt>
          <dd>{formatDateTime(connection.created_at)}</dd>
          <dt>Updated</dt>
          <dd>{formatDateTime(connection.updated_at)}</dd>
        </Details>
        {canManage ? (
          <TestButton projectSlug={projectSlug} slug={slug} />
        ) : (
          <p className="mt-3 text-muted">Only the project owners can test this connection or browse it.</p>
        )}
      </Card>
      {canManage && (
        <>
          {connection.kind === 'postgres' ? (
            <>
              <SourceTablesCard projectSlug={projectSlug} slug={slug} />
              <PostgresSettingsForm
                projectSlug={projectSlug}
                slug={slug}
                initial={connection.settings}
              />
            </>
          ) : (
            <RestApiSettingsForm
              projectSlug={projectSlug}
              slug={slug}
              initial={connection.settings}
            />
          )}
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
              This deletes the connection and its saved secret. Ingestions that use it must be
              deleted, or changed to use another connection, first.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function PostgresDetails({ settings }: { settings: PostgresSettings }) {
  return (
    <>
      <dt>Kind</dt>
      <dd>PostgreSQL</dd>
      <dt>Database</dt>
      <dd>
        <code>{formatDatabase(settings)}</code>
      </dd>
      <dt>User</dt>
      <dd>
        <code>{settings.user}</code>
      </dd>
      <dt>TLS</dt>
      <dd>
        <code>{settings.sslmode}</code>
      </dd>
    </>
  )
}

const AUTH_NAMES = {
  none: 'none',
  bearer: 'bearer token',
  api_key: 'API key',
  basic: 'HTTP basic',
  oauth2_client_credentials: 'OAuth2 client credentials',
}

function RestApiDetails({ settings }: { settings: RestApiSettings }) {
  const auth = settings.auth ?? { type: 'none' }
  const headers = Object.keys(settings.headers)

  return (
    <>
      <dt>Kind</dt>
      <dd>REST API</dd>
      <dt>Base URL</dt>
      <dd>
        <code>{settings.base_url}</code>
      </dd>
      <dt>Sign in</dt>
      <dd>
        {AUTH_NAMES[auth.type]}
        {auth.type === 'api_key' && (
          <>
            {' '}
            <code>{auth.name}</code> in the {auth.location}
          </>
        )}
        {auth.type === 'basic' && (
          <>
            {' '}
            as <code>{auth.username}</code>
          </>
        )}
        {auth.type === 'oauth2_client_credentials' && (
          <>
            {' '}
            as <code>{auth.client_id}</code> from <code>{auth.token_url}</code>
          </>
        )}
      </dd>
      <dt>Headers</dt>
      <dd>{headers.length > 0 ? <code>{headers.join(', ')}</code> : '—'}</dd>
      <dt>Check path</dt>
      <dd>{settings.check_path ? <code>{settings.check_path}</code> : '—'}</dd>
    </>
  )
}

function TestButton({ projectSlug, slug }: { projectSlug: string; slug: string }) {
  const test = useTestConnection(projectSlug, slug)

  return (
    <div className="mt-4 mb-2 flex items-center gap-4">
      <Button
        type="button"
        disabled={test.isPending}
        onClick={() => test.mutate(undefined, { onSuccess: () => toast.add({ title: 'Connected.' }) })}
      >
        {test.isPending ? 'Connecting…' : 'Test connection'}
      </Button>
      {test.isSuccess && <span className="text-ok">Connected.</span>}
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
    <Card as="form" onSubmit={onSubmit}>
      <h2>Tables</h2>
      <div className="mb-2 flex items-center gap-4">
        <label className="m-0 flex-row items-center gap-2">
          Schema
          <input
            required
            pattern="[A-Za-z_][A-Za-z0-9_]*"
            value={schema}
            onChange={(event) => setSchema(event.target.value)}
          />
        </label>
        <Button type="submit" disabled={tables.isFetching}>
          {tables.isFetching ? 'Reading…' : 'Show tables'}
        </Button>
      </div>
      <ErrorMessage error={tables.error} />
      {tables.data &&
        (tables.data.length === 0 ? (
          <p className="text-muted">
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
                        <code>{column.name}</code> <span className="text-muted">{column.type}</span>
                      </span>
                    ))}
                  </td>
                  <td>
                    {table.primary_key.length > 0 ? (
                      <code>{table.primary_key.join(', ')}</code>
                    ) : (
                      <span className="text-muted">none</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
    </Card>
  )
}

function PostgresSettingsForm({
  projectSlug,
  slug,
  initial,
}: {
  projectSlug: string
  slug: string
  initial: PostgresSettings
}) {
  const update = useUpdateConnection(projectSlug, slug)
  const [settings, setSettings] = useState(initial)
  const [password, setPassword] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { settings, ...(password ? { secret: password } : {}) },
      {
        onSuccess: () => {
          setPassword('')
          toast.add({ title: 'Settings saved.' })
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <PostgresFields settings={settings} onChange={setSettings} />
      <label>
        New password
        <input
          type="password"
          autoComplete="new-password"
          maxLength={5000}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <small className="text-muted">Leave empty to keep the saved one.</small>
      </label>
      <ErrorMessage error={update.error} />
      {update.isSuccess && !update.isPending && <p className="text-ok">Saved.</p>}
      <Button type="submit" disabled={update.isPending}>
        {update.isPending ? 'Saving…' : 'Save settings'}
      </Button>
    </Card>
  )
}

function RestApiSettingsForm({
  projectSlug,
  slug,
  initial,
}: {
  projectSlug: string
  slug: string
  initial: RestApiSettings
}) {
  const update = useUpdateConnection(projectSlug, slug)
  const [settings, setSettings] = useState(initial)
  const [secret, setSecret] = useState('')
  const authType = settings.auth?.type ?? 'none'
  // Another way to sign in needs its own secret; the same one keeps the saved secret.
  const needsSecret = authType !== 'none' && authType !== (initial.auth?.type ?? 'none')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { settings, ...(secret && authType !== 'none' ? { secret } : {}) },
      {
        onSuccess: () => {
          setSecret('')
          toast.add({ title: 'Settings saved.' })
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <RestApiFields settings={settings} onChange={setSettings} />
      {authType !== 'none' && (
        <label>
          {needsSecret ? SECRET_LABELS[authType] : `New ${SECRET_LABELS[authType].toLowerCase()}`}
          <input
            required={needsSecret}
            type="password"
            autoComplete="new-password"
            maxLength={5000}
            value={secret}
            onChange={(event) => setSecret(event.target.value)}
          />
          {!needsSecret && <small className="text-muted">Leave empty to keep the saved one.</small>}
        </label>
      )}
      <ErrorMessage error={update.error} />
      {update.isSuccess && !update.isPending && <p className="text-ok">Saved.</p>}
      <Button type="submit" disabled={update.isPending}>
        {update.isPending ? 'Saving…' : 'Save settings'}
      </Button>
    </Card>
  )
}

function ConnectionNotFound() {
  const { project: projectSlug, connection: slug } = Route.useParams()

  return (
    <Card>
      <h2>Connection not found</h2>
      <p>
        There is no connection with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/connections" params={{ project: projectSlug }}>
        Back to connections
      </Link>
    </Card>
  )
}
