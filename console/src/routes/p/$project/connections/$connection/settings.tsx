import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { ConnectionUpdate, Connector } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import {
  connectionQuery,
  useConnector,
  useRenameConnection,
  useUpdateConnection,
} from '@/features/connections/api'
import { ConnectionFields } from '@/features/connections/ConnectionFields'
import { useCanManageProject } from '@/features/projects/api'
import type { Values } from '@/lib/jsonSchema'

export const Route = createFileRoute('/p/$project/connections/$connection/settings')({
  component: ConnectionSettings,
})

function ConnectionSettings() {
  const { project, connection: slug } = Route.useParams()
  const { data: connection } = useSuspenseQuery(connectionQuery(project, slug))
  const connector = useConnector(connection.kind)
  const canManage = useCanManageProject(project)
  const rename = useRenameConnection(project, slug)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change a connection.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      <SettingsForm
        key={slug}
        project={project}
        slug={slug}
        connector={connector}
        saved={connection.settings}
      />
      <DisplayNameForm displayName={connection.display_name} rename={rename} />
    </div>
  )
}

function SettingsForm({
  project,
  slug,
  connector,
  saved,
}: {
  project: string
  slug: string
  connector: Connector
  saved: Values
}) {
  const update = useUpdateConnection(project, slug)
  const [settings, setSettings] = useState(saved)
  const [secret, setSecret] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { settings: settings as ConnectionUpdate['settings'], ...(secret ? { secret } : {}) },
      {
        onSuccess: (updated) => {
          setSettings(updated.settings)
          setSecret('')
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
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      <ErrorMessage error={update.error} />
      <Button type="submit" disabled={update.isPending}>
        {update.isPending ? 'Saving…' : 'Save settings'}
      </Button>
    </Card>
  )
}
