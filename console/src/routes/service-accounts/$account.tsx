import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type ServiceAccountDetail, type Token, type TokenCreate } from '../../api/client'
import { meQuery } from '../../api/me'
import {
  serviceAccountQuery,
  tokensQuery,
  useCreateToken,
  useDeleteServiceAccount,
  useRenameServiceAccount,
  useRevokeToken,
} from '../../api/serviceAccounts'
import { Button } from '../../components/Button'
import { Card } from '../../components/Card'
import { DeleteForm } from '../../components/DeleteForm'
import { Details } from '../../components/Details'
import { ErrorMessage } from '../../components/ErrorMessage'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Notice'
import { PageHeader } from '../../components/PageHeader'
import { formatDateTime } from '../../lib/format'
import { SLUG_PATTERN } from '../../lib/slug'
import { badgeStyles } from '../../lib/styles'

export const Route = createFileRoute('/service-accounts/$account')({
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

const BACK = <Link to="/service-accounts">Service accounts</Link>

function ServiceAccountPage() {
  const { data: me } = useSuspenseQuery(meQuery())
  if (!me.is_platform_admin) {
    return (
      <>
        <PageHeader back={BACK} title="Service account" />
        <p className="text-muted">Only platform admins manage service accounts.</p>
      </>
    )
  }
  return <ServiceAccount />
}

function ServiceAccount() {
  const { account: id } = Route.useParams()
  const { data: account } = useSuspenseQuery(serviceAccountQuery(id))
  const navigate = useNavigate()
  const remove = useDeleteServiceAccount(id)

  return (
    <>
      <PageHeader back={BACK} title={account.name} />
      <AccessCard account={account} />
      <TokensCard id={id} />
      <NameForm id={id} name={account.name} />
      <DeleteForm
        noun="service account"
        slug={account.name}
        remove={remove}
        onDeleted={() => navigate({ to: '/service-accounts' })}
      >
        <p>
          This deletes the service account: its tokens stop working at once, and it leaves every
          project and endpoint it was added to.
        </p>
      </DeleteForm>
    </>
  )
}

function AccessCard({ account }: { account: ServiceAccountDetail }) {
  return (
    <Card>
      <h2>What it may reach</h2>
      <Details>
        <dt>Subject</dt>
        <dd>
          {account.subject ? (
            <code>{account.subject}</code>
          ) : (
            <span className="text-muted">None: it uses only tokens from Ternakdata</span>
          )}
        </dd>
        <dt>Projects</dt>
        <dd>
          {account.projects.length === 0 ? (
            <span className="text-muted">None</span>
          ) : (
            account.projects.map((access, index) => (
              <span key={access.project}>
                {index > 0 && ', '}
                <Link to="/p/$project/members" params={{ project: access.project }}>
                  {access.project}
                </Link>{' '}
                <span className="text-muted">({access.role})</span>
              </span>
            ))
          )}
        </dd>
        <dt>Endpoints</dt>
        <dd>
          {account.endpoints.length === 0 ? (
            <span className="text-muted">None</span>
          ) : (
            account.endpoints.map((access, index) => (
              <span key={`${access.project}/${access.endpoint}`}>
                {index > 0 && ', '}
                <Link
                  to="/p/$project/endpoints/$endpoint"
                  params={{ project: access.project, endpoint: access.endpoint }}
                >
                  {access.project}/{access.endpoint}
                </Link>
              </span>
            ))
          )}
        </dd>
        <dt>Created</dt>
        <dd>{formatDateTime(account.created_at)}</dd>
      </Details>
      <p className="mt-3 text-muted">
        Project owners give it access on their project's Members page, or on an endpoint's page as a
        consumer, by its name.
      </p>
    </Card>
  )
}

const LIFETIMES: { value: string; label: string }[] = [
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: '1 year' },
  { value: '', label: 'No expiry' },
]

function TokensCard({ id }: { id: string }) {
  const { data: tokens } = useSuspenseQuery(tokensQuery(id))
  const create = useCreateToken(id)
  const revoke = useRevokeToken(id)
  const [name, setName] = useState('')
  const [lifetime, setLifetime] = useState('90')
  // When the page opened: whether a token has expired since does not need to be live.
  const [now] = useState(Date.now)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const body: TokenCreate = {
      name,
      expires_in_days: lifetime === '' ? null : (Number(lifetime) as 30 | 90 | 365),
    }
    create.mutate(body, { onSuccess: () => setName('') })
  }

  return (
    <Card>
      <h2>Tokens</h2>
      <p className="text-muted">
        A token acts as this service account, with all it may reach. Give each app or job its own,
        so you can revoke one without the others.
      </p>
      {create.data && <NewToken token={create.data.token} />}
      {tokens.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Starts with</th>
              <th>Created</th>
              <th>Expires</th>
              <th>Last used</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {tokens.map((token) => (
              <tr key={token.id}>
                <td>{token.name}</td>
                <td>
                  <code>{token.prefix}…</code>
                </td>
                <td>{formatDateTime(token.created_at)}</td>
                <td>{token.expires_at ? formatDateTime(token.expires_at) : 'Never'}</td>
                <td>
                  {token.last_used_at ? (
                    formatDateTime(token.last_used_at)
                  ) : (
                    <span className="text-muted">Never</span>
                  )}
                </td>
                <td>
                  <TokenState
                    token={token}
                    now={now}
                    revoking={revoke.isPending}
                    onRevoke={() => revoke.mutate(token.id)}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorMessage error={revoke.error} />
      <form onSubmit={onSubmit}>
        <h3>Create a token</h3>
        <label>
          Name
          <input
            required
            maxLength={100}
            autoComplete="off"
            placeholder="production"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <small className="text-muted">Where it is used, to tell it apart.</small>
        </label>
        <label>
          Expires after
          <select value={lifetime} onChange={(event) => setLifetime(event.target.value)}>
            {LIFETIMES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <ErrorMessage error={create.error} />
        <Button type="submit" disabled={create.isPending}>
          {create.isPending ? 'Creating…' : 'Create token'}
        </Button>
      </form>
    </Card>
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
    return <span className={badgeStyles('neutral')}>revoked</span>
  }
  if (token.expires_at && Date.parse(token.expires_at) <= now) {
    return <span className={badgeStyles('neutral')}>expired</span>
  }
  return (
    <Button type="button" variant="quiet" disabled={revoking} onClick={onRevoke}>
      Revoke
    </Button>
  )
}

/** The token just created. Shown only now: Ternakdata keeps only its hash. */
function NewToken({ token }: { token: string }) {
  const [copied, setCopied] = useState(false)
  const curl = `curl -H "Authorization: Bearer ${token}" '${window.location.origin}/api/v1/me'`

  function copy() {
    void navigator.clipboard.writeText(token).then(() => setCopied(true))
  }

  return (
    <Notice className="py-3">
      <p>
        <strong>Copy the token now.</strong> It is not shown again: if it is lost, create another
        and revoke this one.
      </p>
      <div className="mb-2 flex items-center gap-4">
        <code className="wrap-anywhere">{token}</code>
        <Button type="button" onClick={copy}>
          <Icon name={copied ? 'check' : 'copy'} />
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
      <p className="text-muted">Try it: this answers with who the token acts as.</p>
      <pre className="mb-0 max-h-[50vh] overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere">
        {curl}
      </pre>
    </Notice>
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
    <Card as="form" onSubmit={onSubmit}>
      <h2>Name</h2>
      <label>
        Name
        <input
          required
          pattern={SLUG_PATTERN}
          autoComplete="off"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <small className="text-muted">
          Its tokens and access stay: they belong to the account, not to its name.
        </small>
      </label>
      <ErrorMessage error={rename.error} />
      <Button type="submit" disabled={rename.isPending || value === name}>
        {rename.isPending ? 'Saving…' : 'Save'}
      </Button>
    </Card>
  )
}

function ServiceAccountNotFound() {
  return (
    <Card>
      <h2>Service account not found</h2>
      <Link to="/service-accounts">Back to service accounts</Link>
    </Card>
  )
}
