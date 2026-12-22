import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type ServiceAccountDetail, type Token, type TokenCreate } from '@/api/client'
import { meQuery } from '@/api/me'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Details } from '@/components/ui/Details'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import {
  serviceAccountQuery,
  tokensQuery,
  useCreateToken,
  useDeleteServiceAccount,
  useRenameServiceAccount,
  useRevokeToken,
} from '@/features/service-accounts/api'
import { createdSearch } from '@/lib/created'
import { formatDateTime } from '@/lib/format'
import { ACCOUNT_NAME_PATTERN } from '@/lib/accountName'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/service-accounts/$account')({
  staticData: { template: true },
  validateSearch: createdSearch,
  loader: async ({ context, params }) => {
    const me = await context.queryClient.ensureQueryData(meQuery())
    if (!me.is_platform_admin) {
      return
    }
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(serviceAccountQuery(params.account)),
        context.queryClient.ensureQueryData(tokensQuery(params.account)),
      ])
    } catch (error) {
      // 422: not a UUID at all.
      if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: ServiceAccountNotFound,
  component: ServiceAccountPage,
})

function ServiceAccountPage() {
  const { data: me } = useSuspenseQuery(meQuery())
  if (!me.is_platform_admin) {
    return (
      <div className="flex flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader
          breadcrumb={[{ label: 'Service accounts', to: '/service-accounts' }, { label: 'Service account' }]}
          title="Service account"
        />
        <p className="m-0 text-muted">Only platform admins manage service accounts.</p>
      </div>
    )
  }
  return <ServiceAccount />
}

function ServiceAccount() {
  const { account: id } = Route.useParams()
  const { created } = Route.useSearch()
  const { data: account } = useSuspenseQuery(serviceAccountQuery(id))
  const { data: tokens } = useSuspenseQuery(tokensQuery(id))
  const navigate = useNavigate()
  const remove = useDeleteServiceAccount(id)
  const revoke = useRevokeToken(id)
  const [creatingToken, setCreatingToken] = useState(false)
  const [newToken, setNewToken] = useState<string | null>(null)
  // When the page opened: whether a token has expired since does not need to be live.
  const [now] = useState(Date.now)

  return (
    <DetailPage
      kind="Service account"
      breadcrumb={[
        { label: 'Service accounts', to: '/service-accounts' },
        { label: account.name },
      ]}
      title={account.name}
      summary={`Created ${formatDateTime(account.created_at)}`}
      action={
        <Button type="button" onClick={() => setCreatingToken(true)}>
          <Icon name="plus" />
          Create token
        </Button>
      }
      remove={{
        noun: 'service account',
        name: account.name,
        remove,
        onDeleted: () => void navigate({ to: '/service-accounts' }),
        children: (
          <p>
            This deletes the service account: its tokens stop working at once, and it leaves every
            project and endpoint it was added to.
          </p>
        ),
      }}
    >
      {created && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => void navigate({ to: '.', search: {}, replace: true })}
        >
          Created service account <strong>{account.name}</strong>.
        </Banner>
      )}
      {newToken && <NewTokenBanner token={newToken} onDismiss={() => setNewToken(null)} />}
      <AccessDetails account={account} />
      <section className="flex flex-col gap-3">
        <h2 className="m-0">Tokens</h2>
        <p className="m-0 text-muted">
          A token acts as this service account, with all it may reach. Give each app or job its
          own, so you can revoke one without the others.
        </p>
        <ErrorMessage error={revoke.error} />
        {tokens.length === 0 ? (
          <EmptyState
            title="No tokens yet"
            action={
              <Button type="button" variant="quiet" onClick={() => setCreatingToken(true)}>
                <Icon name="plus" />
                Create token
              </Button>
            }
          >
            Create a token to call the API or MCP server as this service account.
          </EmptyState>
        ) : (
          <Table className="min-w-[44rem]">
            <TableHead>
              <TableRow>
                <TableColumnHeader>Name</TableColumnHeader>
                <TableColumnHeader>Starts with</TableColumnHeader>
                <TableColumnHeader>Created</TableColumnHeader>
                <TableColumnHeader>Expires</TableColumnHeader>
                <TableColumnHeader>Last used</TableColumnHeader>
                <TableColumnHeader>Actions</TableColumnHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {tokens.map((token) => (
                <TableRow key={token.id}>
                  <TableRowHeader>{token.name}</TableRowHeader>
                  <TableCell>
                    <code>{token.prefix}…</code>
                  </TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {formatDateTime(token.created_at)}
                  </TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {token.expires_at ? formatDateTime(token.expires_at) : 'Never'}
                  </TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {token.last_used_at ? (
                      formatDateTime(token.last_used_at)
                    ) : (
                      <span className="text-muted">-</span>
                    )}
                  </TableCell>
                  <TableCell>
                    <TokenState
                      token={token}
                      now={now}
                      revoking={revoke.isPending}
                      onRevoke={() => revoke.mutate(token.id)}
                    />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </section>
      <NameForm id={id} name={account.name} />
      <CreateTokenDialog
        id={id}
        open={creatingToken}
        onOpenChange={setCreatingToken}
        onCreated={setNewToken}
      />
    </DetailPage>
  )
}

function AccessDetails({ account }: { account: ServiceAccountDetail }) {
  return (
    <section className="flex flex-col gap-2">
      <Details>
        <dt>Projects</dt>
        <dd>
          {account.projects.length === 0 ? (
            <span className="text-muted">-</span>
          ) : (
            account.projects.map((access, index) => (
              <span key={access.project.id}>
                {index > 0 && ', '}
                <Link to="/p/$project/members" params={{ project: access.project.id }}>
                  {access.project.display_name}
                </Link>{' '}
                <span className="text-muted">({access.role})</span>
              </span>
            ))
          )}
        </dd>
        <dt>Shares</dt>
        <dd>
          {account.shares.length === 0 ? (
            <span className="text-muted">-</span>
          ) : (
            account.shares.map((access, index) => (
              <span key={access.share.id}>
                {index > 0 && ', '}
                <Link
                  to="/p/$project/sharing/$share"
                  params={{ project: access.project.id, share: access.share.id }}
                >
                  {access.project.display_name} / {access.share.display_name}
                </Link>
              </span>
            ))
          )}
        </dd>
      </Details>
      <p className="m-0 text-sm text-muted">
        Project owners give it access on their project&apos;s Members page, or on a share&apos;s
        Consumers tab, by its name.
      </p>
    </section>
  )
}

const LIFETIMES: { value: string; label: string }[] = [
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: '1 year' },
  { value: '', label: 'No expiry' },
]

function CreateTokenDialog({
  id,
  open,
  onOpenChange,
  onCreated,
}: {
  id: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreated: (token: string) => void
}) {
  const create = useCreateToken(id)
  const [name, setName] = useState('')
  const [lifetime, setLifetime] = useState('90')

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName('')
      setLifetime('90')
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Create token"
        description="The token is shown once after creation; Ternakdata keeps only its hash."
      >
        <DialogForm
          submit="Create token"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          onSubmit={() => {
            const body: TokenCreate = {
              name,
              expires_in_days: lifetime === '' ? null : (Number(lifetime) as 30 | 90 | 365),
            }
            create.mutate(body, {
              onSuccess: (created) => {
                handleOpenChange(false)
                onCreated(created.token)
              },
            })
          }}
        >
          <Field>
            <FieldLabel>Name</FieldLabel>
            <FieldInput
              required
              maxLength={100}
              autoComplete="off"
              placeholder="production"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <FieldDescription>Where it is used, to tell it apart.</FieldDescription>
          </Field>
          <label>
            Expires after
            <Select value={lifetime} onValueChange={setLifetime} options={LIFETIMES} />
          </label>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

function TokenState({
  token,
  now,
  revoking,
  onRevoke,
}: {
  token: Token
  now: number
  revoking: boolean
  onRevoke: () => void
}) {
  if (token.revoked_at) {
    return <Badge>revoked</Badge>
  }
  if (token.expires_at && Date.parse(token.expires_at) <= now) {
    return <Badge>expired</Badge>
  }
  return (
    <Button type="button" variant="quiet" size="sm" disabled={revoking} onClick={onRevoke}>
      Revoke
    </Button>
  )
}

/** The token just created. Shown only now: Ternakdata keeps only its hash. */
function NewTokenBanner({ token, onDismiss }: { token: string; onDismiss: () => void }) {
  const [copied, setCopied] = useState(false)
  const curl = `curl -H "Authorization: Bearer ${token}" '${window.location.origin}/api/v1/me'`

  function copy() {
    void navigator.clipboard.writeText(token).then(() => setCopied(true))
  }

  return (
    <Banner tone="warn" role="status" className="mb-0" onDismiss={onDismiss}>
      <p className="mt-0 mb-2">
        <strong>Copy the token now.</strong> It is not shown again: if it is lost, create another
        and revoke this one.
      </p>
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <code className="wrap-anywhere">{token}</code>
        <Button type="button" size="sm" onClick={copy}>
          <Icon name={copied ? 'check' : 'copy'} />
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
      <p className="mt-0 mb-1.5 text-muted">Try it: this answers with who the token acts as.</p>
      <pre className="m-0 max-h-[50vh] overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere">
        {curl}
      </pre>
    </Banner>
  )
}

function NameForm({ id, name }: { id: string; name: string }) {
  const rename = useRenameServiceAccount(id)
  const [value, setValue] = useState(name)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    rename.mutate(value)
  }

  return (
    <Card as="form" onSubmit={onSubmit} className="max-w-[40rem]">
      <h2>Rename</h2>
      <label>
        Name
        <input
          required
          pattern={ACCOUNT_NAME_PATTERN}
          autoComplete="off"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <small className="text-muted">
          Its tokens and access stay: they belong to the account, not to its name.
        </small>
      </label>
      {rename.isSuccess && !rename.isPending && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => rename.reset()}>
          Name saved.
        </Banner>
      )}
      <ErrorMessage error={rename.error} />
      <div>
        <Button type="submit" disabled={rename.isPending || value === name}>
          {rename.isPending ? 'Saving…' : 'Save'}
        </Button>
      </div>
    </Card>
  )
}

function ServiceAccountNotFound() {
  return (
    <>
      <h1 className="sr-only">Service account</h1>
      <EmptyState
        title="Service account not found"
        className="m-8"
        action={
          <Link to="/service-accounts" className={buttonStyles('quiet')}>
            Back to service accounts
          </Link>
        }
      >
        There is no service account with this ID.
      </EmptyState>
    </>
  )
}
