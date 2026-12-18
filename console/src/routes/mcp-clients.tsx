import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { McpClient } from '@/api/client'
import { meQuery } from '@/api/me'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { mcpClientsQuery, useDeleteMcpClient, useRegisterMcpClient } from '@/features/oauth/api'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/mcp-clients')({
  staticData: { template: true },
  loader: async ({ context }) => {
    const me = await context.queryClient.ensureQueryData(meQuery())
    if (me.is_platform_admin) {
      await context.queryClient.ensureQueryData(mcpClientsQuery())
    }
  },
  component: McpClientsPage,
})

function McpClientsPage() {
  const { data: me } = useSuspenseQuery(meQuery())
  if (!me.is_platform_admin) {
    return (
      <div className="flex flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={[{ label: 'MCP clients' }]} title="MCP clients" />
        <EmptyState
          title="Platform admins only"
          action={
            <Link to="/projects" className={buttonStyles('quiet')}>
              Back to projects
            </Link>
          }
        >
          Only platform admins register MCP clients.
        </EmptyState>
      </div>
    )
  }
  return <McpClientList />
}

function McpClientList() {
  const { data: clients } = useSuspenseQuery(mcpClientsQuery())
  const remove = useDeleteMcpClient()
  const [registering, setRegistering] = useState(false)
  const [createdId, setCreatedId] = useState<string | null>(null)

  const columns: ListColumn<McpClient>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '24%',
      sortValue: (client) => client.name,
      cell: (client) => client.name,
    },
    {
      header: 'Client ID',
      width: '26%',
      sortValue: (client) => client.client_id,
      cell: (client) => <code className="wrap-anywhere">{client.client_id}</code>,
    },
    {
      header: 'Redirect URIs',
      width: '28%',
      cell: (client) => (
        <div className="flex flex-col gap-0.5">
          {client.redirect_uris.map((uri) => (
            <code key={uri} className="wrap-anywhere">
              {uri}
            </code>
          ))}
        </div>
      ),
    },
    {
      header: 'Registered',
      width: '14%',
      sortValue: (client) => client.created_at,
      cell: (client) => (
        <span className="whitespace-nowrap tabular-nums">{formatDateTime(client.created_at)}</span>
      ),
    },
    {
      header: 'Actions',
      cell: (client) => (
        <Button
          type="button"
          variant="quiet"
          size="sm"
          disabled={remove.isPending}
          onClick={() => remove.mutate(client.client_id)}
        >
          Delete
        </Button>
      ),
    },
  ]

  return (
    <>
      <ListPage
        breadcrumb={[{ label: 'MCP clients' }]}
        title="MCP clients"
        action={
          <Button type="button" onClick={() => setRegistering(true)}>
            <Icon name="plus" />
            Register client
          </Button>
        }
        banner={
          (createdId || remove.error) && (
            <div className="flex flex-col gap-2">
              {createdId && (
                <NewClientBanner clientId={createdId} onDismiss={() => setCreatedId(null)} />
              )}
              <ErrorMessage error={remove.error} />
            </div>
          )
        }
        noun={['MCP client', 'MCP clients']}
        rows={clients}
        columns={columns}
        rowKey={(client) => client.client_id}
        filterText={(client) =>
          `${client.name} ${client.client_id} ${client.redirect_uris.join(' ')}`
        }
        filterPlaceholder="Filter by name, client ID or redirect URI"
        initialSort={{ column: 3, direction: 'descending' }}
        empty={
          <EmptyState
            title="No MCP clients registered"
            action={
              <Button type="button" variant="quiet" onClick={() => setRegistering(true)}>
                <Icon name="plus" />
                Register client
              </Button>
            }
          >
            Most AI agents use a client metadata document and need no registration. Register apps
            here that have none.
          </EmptyState>
        }
      />
      <RegisterMcpClientDialog
        open={registering}
        onOpenChange={setRegistering}
        onRegistered={setCreatedId}
      />
    </>
  )
}

function RegisterMcpClientDialog({
  open,
  onOpenChange,
  onRegistered,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onRegistered: (clientId: string) => void
}) {
  const register = useRegisterMcpClient()
  const [name, setName] = useState('')
  const [uris, setUris] = useState('')

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName('')
      setUris('')
      register.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Register MCP client"
        description="Configure the app with the client ID it gets; it needs no secret."
      >
        <DialogForm
          submit="Register client"
          pending="Registering…"
          error={register.error}
          isPending={register.isPending}
          onSubmit={() => {
            const redirectUris = uris
              .split('\n')
              .map((uri) => uri.trim())
              .filter((uri) => uri !== '')
            register.mutate(
              { name, redirect_uris: redirectUris },
              {
                onSuccess: (created) => {
                  handleOpenChange(false)
                  onRegistered(created.client_id)
                },
              },
            )
          }}
        >
          <Field>
            <FieldLabel>Name</FieldLabel>
            <FieldInput
              required
              maxLength={100}
              autoComplete="off"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <FieldDescription>Shown to people when it asks to connect.</FieldDescription>
          </Field>
          <Field>
            <FieldLabel>Redirect URIs</FieldLabel>
            <FieldInput
              render={<textarea rows={3} placeholder="http://127.0.0.1/callback" />}
              required
              autoComplete="off"
              value={uris}
              onChange={(event) => setUris(event.target.value)}
            />
            <FieldDescription>
              One per line, exactly as the app sends them. For an app on the person&apos;s own
              machine (http://127.0.0.1, http://[::1] or http://localhost), any port matches.
            </FieldDescription>
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

function NewClientBanner({ clientId, onDismiss }: { clientId: string; onDismiss: () => void }) {
  const [copied, setCopied] = useState(false)

  function copy() {
    void navigator.clipboard.writeText(clientId).then(() => setCopied(true))
  }

  return (
    <Banner tone="ok" role="status" className="mb-0" onDismiss={onDismiss}>
      <p className="mt-0 mb-2">
        Registered. Configure the app with this client ID; it needs no secret.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <code className="wrap-anywhere">{clientId}</code>
        <Button type="button" size="sm" onClick={copy}>
          <Icon name={copied ? 'check' : 'copy'} />
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
    </Banner>
  )
}
