import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import type { FormEvent } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { useWhoFields } from '@/components/WhoFields'
import { useCanManageProject } from '@/features/projects/api'
import { consumersQuery, useAddConsumer, useRemoveConsumer } from '@/features/sharing/api'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/sharing/$share/_tabs/consumers')({
  component: ShareConsumers,
})

function ShareConsumers() {
  const { project, share: slug } = Route.useParams()
  const { data: consumers } = useSuspenseQuery(consumersQuery(project, slug))
  const canManage = useCanManageProject(project)
  const remove = useRemoveConsumer(project, slug)

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-muted">
        Who may read this share besides the project&apos;s members: people, or apps with a service
        account. They see its endpoints and how to call them, not their queries, and nothing else
        of the project.
      </p>
      {consumers.length === 0 ? (
        <EmptyState title="No consumers yet">
          {canManage
            ? 'Add a person or a service account below to let them read this share.'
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
                {consumer.name !== null ? (
                  <>
                    <TableRowHeader>
                      <code>{consumer.name}</code>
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
      {canManage && <AddConsumerForm project={project} share={slug} />}
    </div>
  )
}

function AddConsumerForm({ project, share }: { project: string; share: string }) {
  const add = useAddConsumer(project, share)
  const { who, fields, reset } = useWhoFields()

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    add.mutate(who, { onSuccess: reset })
  }

  return (
    <Card as="form" onSubmit={onSubmit} className="max-w-[40rem]">
      <h2>Add a consumer</h2>
      {fields}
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
