import { useSuspenseQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field } from '@/components/ui/Field'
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
import { membersQuery } from '@/features/projects/api'
import { accountUsersQuery, useGiveUse, useTakeUse } from '@/features/service-accounts/api'
import { candidates, memberLabel } from '@/features/service-accounts/candidates'

/** Who has use permission on a service account. Owners give and take it. */
export function AccountUsers({
  project,
  account,
  canManage,
}: {
  project: string
  account: string
  canManage: boolean
}) {
  const { data: users } = useSuspenseQuery(accountUsersQuery(project, account))
  const take = useTakeUse(project, account)

  return (
    <section className="flex flex-col gap-3">
      <h2 className="m-0">Who may use it</h2>
      <p className="m-0 text-muted">
        They may publish the transformations and jobs that run as it, and start its targets with any
        parameters. Project owners always may.
      </p>
      {users.length === 0 ? (
        <EmptyState title="Only project owners">
          {canManage
            ? 'Let a member use it below: a person, or another service account.'
            : 'The project owners let members use it.'}
        </EmptyState>
      ) : (
        <Table>
          <TableHead>
            <TableRow>
              <TableColumnHeader>Name</TableColumnHeader>
              <TableColumnHeader>Email</TableColumnHeader>
              {canManage && <TableColumnHeader>Actions</TableColumnHeader>}
            </TableRow>
          </TableHead>
          <TableBody>
            {users.map((user) => (
              <TableRow key={user.user_id}>
                <TableRowHeader>
                  {user.service_account ? (
                    <Link
                      to="/p/$project/service-accounts/$account"
                      params={{ project, account: user.service_account.id }}
                    >
                      {user.service_account.name}
                    </Link>
                  ) : (
                    <>
                      {user.display_name ?? <span className="text-muted">Not logged in yet</span>}{' '}
                      {user.pending && <Badge tone="warn">invited</Badge>}
                    </>
                  )}
                </TableRowHeader>
                <TableCell>
                  {user.email ?? <span className="text-muted">Service account</span>}
                </TableCell>
                {canManage && (
                  <TableCell>
                    <Button
                      type="button"
                      variant="quiet"
                      size="sm"
                      aria-label={`Remove ${memberLabel(user)}`}
                      disabled={take.isPending}
                      onClick={() => take.mutate(user.user_id)}
                    >
                      Remove
                    </Button>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      <ErrorMessage error={take.error} />
      {canManage && <GiveUse project={project} account={account} />}
    </section>
  )
}

function GiveUse({ project, account }: { project: string; account: string }) {
  const { data: members } = useSuspenseQuery(membersQuery(project))
  const { data: users } = useSuspenseQuery(accountUsersQuery(project, account))
  const give = useGiveUse(project, account)
  const [picked, setPicked] = useState('')
  const options = candidates(members, users, account)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    give.mutate(picked, { onSuccess: () => setPicked('') })
  }

  return (
    <form onSubmit={onSubmit} className="flex max-w-[40rem] flex-col gap-2">
      <Field label="Let a member use it">
        <div className="flex flex-wrap gap-2">
          <Select
            className="min-w-0 flex-1"
            placeholder={options.length > 0 ? 'Pick a member' : 'No other member'}
            disabled={options.length === 0}
            value={picked}
            onValueChange={setPicked}
            options={options.map((member) => ({
              value: member.user_id,
              label: memberLabel(member),
            }))}
          />
          <Button type="submit" variant="quiet" disabled={picked === '' || give.isPending}>
            {give.isPending ? 'Adding…' : 'Add'}
          </Button>
        </div>
      </Field>
      <ErrorMessage error={give.error} />
    </form>
  )
}
