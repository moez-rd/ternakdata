import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '@/api/me'
import { mcpClientsQuery, useDeleteMcpClient, useRegisterMcpClient } from '@/features/oauth/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Banner } from '@/components/ui/Banner'
import { formatDateTime } from '@/lib/format'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/mcp-clients')({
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
      <Card>
        <h2>MCP clients</h2>
        <p>Only platform admins register MCP clients.</p>
        <Link to="/projects">Back to projects</Link>
      </Card>
    )
  }
  return <McpClientList />
}

function McpClientList() {
  const { data: clients } = useSuspenseQuery(mcpClientsQuery())
  const remove = useDeleteMcpClient()

  return (
    <>
      <PageHeader title="MCP clients" />
      <p className="text-muted">
        Most AI agents need no registration: their client ID is the web address of a document that
        describes them. Register here the ones that have none, and give them the client ID.
        Deleting one signs out everyone who connected it.
      </p>
      {clients.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Client ID</th>
              <th>Redirect URIs</th>
              <th>Registered</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {clients.map((client) => (
              <tr key={client.client_id}>
                <td>{client.name}</td>
                <td>
                  <code className="wrap-anywhere">{client.client_id}</code>
                </td>
                <td>
                  {client.redirect_uris.map((uri) => (
                    <code key={uri} className="block wrap-anywhere">
                      {uri}
                    </code>
                  ))}
                </td>
                <td>{formatDateTime(client.created_at)}</td>
                <td>
                  <Button
                    type="button"
                    variant="quiet"
                    size="sm"
                    disabled={remove.isPending}
                    onClick={() => remove.mutate(client.client_id)}
                  >
                    Delete
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorMessage error={remove.error} />
      <RegisterForm />
    </>
  )
}

function RegisterForm() {
  const register = useRegisterMcpClient()
  const [name, setName] = useState('')
  const [uris, setUris] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const redirectUris = uris
      .split('\n')
      .map((uri) => uri.trim())
      .filter((uri) => uri !== '')
    register.mutate(
      { name, redirect_uris: redirectUris },
      {
        onSuccess: () => {
          setName('')
          setUris('')
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Register an MCP client</h2>
      {register.data && <NewClient clientId={register.data.client_id} />}
      <label>
        Name
        <input
          required
          maxLength={100}
          autoComplete="off"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <small className="text-muted">Shown to people when it asks to connect.</small>
      </label>
      <label>
        Redirect URIs
        <textarea
          required
          rows={3}
          autoComplete="off"
          placeholder="http://127.0.0.1/callback"
          value={uris}
          onChange={(event) => setUris(event.target.value)}
        />
        <small className="text-muted">
          One per line, exactly as the app sends them. For an app on the person&apos;s own machine
          (http://127.0.0.1, http://[::1] or http://localhost), any port matches.
        </small>
      </label>
      <ErrorMessage error={register.error} />
      <Button type="submit" disabled={register.isPending}>
        {register.isPending ? 'Registering…' : 'Register client'}
      </Button>
    </Card>
  )
}

function NewClient({ clientId }: { clientId: string }) {
  function copy() {
    void navigator.clipboard
      .writeText(clientId)
      .then(() => toast.add({ title: 'Client ID copied to clipboard.' }))
  }

  return (
    <Banner tone="ok" className="py-3">
      <p>Registered. Configure the app with this client ID; it needs no secret.</p>
      <div className="flex items-center gap-4">
        <code className="wrap-anywhere">{clientId}</code>
        <Button type="button" onClick={copy}>
          <Icon name="copy" />
          Copy
        </Button>
      </div>
    </Banner>
  )
}
