import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '../../api/me'
import { useCreateServiceAccount } from '../../api/serviceAccounts'
import { Button } from '../../components/Button'
import { Card } from '../../components/Card'
import { ErrorMessage } from '../../components/ErrorMessage'
import { PageHeader } from '../../components/PageHeader'
import { SLUG_PATTERN } from '../../lib/slug'
import { buttonStyles } from '../../lib/styles'

export const Route = createFileRoute('/service-accounts/new')({
  loader: ({ context }) => context.queryClient.ensureQueryData(meQuery()),
  component: NewServiceAccountPage,
})

function NewServiceAccountPage() {
  const { data: me } = useSuspenseQuery(meQuery())

  return (
    <>
      <PageHeader
        back={<Link to="/service-accounts">Service accounts</Link>}
        title="New service account"
      />
      {me.is_platform_admin ? (
        <CreateServiceAccountForm authEnabled={me.auth_enabled} />
      ) : (
        <p className="text-muted">Only platform admins create service accounts.</p>
      )}
    </>
  )
}

function CreateServiceAccountForm({ authEnabled }: { authEnabled: boolean }) {
  const navigate = useNavigate()
  const create = useCreateServiceAccount()
  const [name, setName] = useState('')
  const [subject, setSubject] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate(
      { name, subject: subject.trim() === '' ? null : subject },
      {
        onSuccess: (account) =>
          navigate({ to: '/service-accounts/$account', params: { account: account.id } }),
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <label>
        Name
        <input
          required
          pattern={SLUG_PATTERN}
          autoComplete="off"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <small className="text-muted">
          3 to 40 lowercase letters, digits or hyphens, starting with a letter, such as{' '}
          <code>finance-dashboard</code>. Project owners add it by this name.
        </small>
      </label>
      {authEnabled && (
        <label>
          Subject at the identity provider (optional)
          <input
            autoComplete="off"
            value={subject}
            onChange={(event) => setSubject(event.target.value)}
          />
          <small className="text-muted">
            Only if it also gets tokens there with its client credentials: the sub claim of those
            tokens. Leave it empty to use only tokens from Ternakdata.
          </small>
        </label>
      )}
      <ErrorMessage error={create.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={create.isPending}>
          {create.isPending ? 'Creating…' : 'Create service account'}
        </Button>
        <Link to="/service-accounts" className={buttonStyles('quiet')}>
          Cancel
        </Link>
      </div>
    </Card>
  )
}
