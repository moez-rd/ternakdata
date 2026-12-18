import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type ConnectionUpdate, type Connector } from '@/api/client'
import {
  connectionQuery,
  useDeleteConnection,
  useRenameConnection,
  useTestConnection,
  useUpdateConnection,
} from '@/features/connections/api'
import { can, connectorsQuery, useConnector } from '@/features/connections/api'
import { useCanManageProject } from '@/features/projects/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { ConnectionDetails, ConnectionFields } from '@/features/connections/ConnectionFields'
import { DeleteForm } from '@/components/DeleteForm'
import { Details } from '@/components/ui/Details'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { ObjectBrowser } from '@/features/connections/ObjectPicker'
import { formatDateTime } from '@/lib/format'
import type { Values } from '@/lib/jsonSchema'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/p/$project/connections/$connection')({
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(connectionQuery(params.project, params.connection)),
        context.queryClient.ensureQueryData(connectorsQuery),
      ])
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
  const connector = useConnector(connection.kind)
  const navigate = useNavigate()
  const rename = useRenameConnection(projectSlug, slug)
  const remove = useDeleteConnection(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <Card>
        <h2>{connection.display_name}</h2>
        <Details>
          <ConnectionDetails connector={connector} settings={connection.settings} />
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
          {can(connector, 'list_objects') && (
            <ObjectBrowser projectSlug={projectSlug} connection={slug} connector={connector} />
          )}
          <SettingsForm
            projectSlug={projectSlug}
            slug={slug}
            connector={connector}
            saved={connection.settings}
          />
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

function SettingsForm({
  projectSlug,
  slug,
  connector,
  saved,
}: {
  projectSlug: string
  slug: string
  connector: Connector
  saved: Values
}) {
  const update = useUpdateConnection(projectSlug, slug)
  const [settings, setSettings] = useState(saved)
  const [secret, setSecret] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { settings: settings as ConnectionUpdate['settings'], ...(secret ? { secret } : {}) },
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
      <ConnectionFields
        connector={connector}
        settings={settings}
        onChange={setSettings}
        secret={secret}
        onSecretChange={setSecret}
        saved={saved}
      />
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
