import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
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
import { useCanManageProject } from '@/features/projects/api'
import { accountLabel } from '@/features/service-accounts/accountName'
import { consumersQuery, useAddConsumer, useRemoveConsumer } from '@/features/sharing/api'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/sharing/collections/$collection/consumers')({
  component: CollectionConsumers,
})

function CollectionConsumers() {
  const { project, collection: id } = Route.useParams()
  const { data: consumers } = useSuspenseQuery(consumersQuery(project, id))
  const canManage = useCanManageProject(project)
  const remove = useRemoveConsumer(project, id)

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-muted">
        Who may call its endpoints besides the project&apos;s members: people, or apps with a
        service account. They see the endpoints and how to call them, not their queries, and
        nothing else of the project.
      </p>
      {consumers.length === 0 ? (
        <EmptyState title="No consumers yet">
          {canManage
            ? 'Add a person or a service account below to let them call its endpoints.'
            : 'The project owners add them.'}
        </EmptyState>
      ) : (
        <Table className="min-w-[36rem]">
          <TableHead>
            <TableRow>
              <TableColumnHeader>Name</TableColumnHeader>
              <TableColumnHeader>Email</TableColumnHeader>
              <TableColumnHeader>Since</TableColumnHeader>
              {canManage && <TableColumnHeader aria-label="Actions" />}
            </TableRow>
          </TableHead>
          <TableBody>
            {consumers.map((consumer) => (
              <TableRow key={consumer.user_id}>
                {consumer.service_account ? (
                  <>
                    <TableRowHeader>
                      {consumer.service_account.project.id === project ? (
                        <Link
                          to="/p/$project/service-accounts/$account"
                          params={{ project, account: consumer.service_account.id }}
                        >
                          {consumer.service_account.name}
                        </Link>
                      ) : (
                        accountLabel(consumer.service_account, project)
                      )}
                    </TableRowHeader>
                    <TableCell className="text-muted">Service account</TableCell>
                  </>
                ) : (
                  <>
                    <TableRowHeader>
                      {consumer.display_name ?? (
                        <span className="text-muted">Not logged in yet</span>
                      )}{' '}
                      {consumer.pending && <Badge tone="warn">invited</Badge>}
                    </TableRowHeader>
                    <TableCell>{consumer.email}</TableCell>
                  </>
                )}
                <TableCell className="whitespace-nowrap tabular-nums">
                  {formatDateTime(consumer.added_at)}
                </TableCell>
                {canManage && (
                  <TableCell>
                    <Button
                      type="button"
                      variant="quiet"
                      size="sm"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(consumer.user_id)}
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
      <ErrorMessage error={remove.error} />
      {canManage && <AddConsumerForm project={project} collection={id} />}
    </div>
  )
}

type ConsumerKind = 'person' | 'service_account'

const KINDS: { value: ConsumerKind; label: string }[] = [
  { value: 'person', label: 'A person, by email' },
  { value: 'service_account', label: 'A service account, by ID' },
]

function AddConsumerForm({ project, collection }: { project: string; collection: string }) {
  const add = useAddConsumer(project, collection)
  const [kind, setKind] = useState<ConsumerKind>('person')
  const [email, setEmail] = useState('')
  const [accountId, setAccountId] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    add.mutate(kind === 'person' ? { email } : { service_account: accountId }, {
      onSuccess: () => {
        setEmail('')
        setAccountId('')
      },
    })
  }

  return (
    <Card as="form" onSubmit={onSubmit} className="max-w-[40rem]">
      <h2>Add a consumer</h2>
      <Field label="Who">
        <Select value={kind} onValueChange={setKind} options={KINDS} />
      </Field>
      {kind === 'person' ? (
        <Field
          key="email"
          label="Email"
          hint="They get in at their first login, once the identity provider has verified it."
        >
          <Input
            required
            type="email"
            autoComplete="off"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </Field>
      ) : (
        <Field
          key="service-account"
          label="ID"
          hint="On the service account's page, in its own project. It may be of any project."
        >
          <Input
            required
            pattern="[0-9a-f]{12}"
            title="The ID is 12 characters: digits and the letters a to f."
            autoComplete="off"
            value={accountId}
            onChange={(event) => setAccountId(event.target.value.trim())}
          />
        </Field>
      )}
      {add.isSuccess && !add.isPending && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => add.reset()}>
          Consumer added.
        </Banner>
      )}
      <ErrorMessage error={add.error} />
      <div>
        <Button type="submit" disabled={add.isPending}>
          {add.isPending ? 'Adding…' : 'Add consumer'}
        </Button>
      </div>
    </Card>
  )
}
