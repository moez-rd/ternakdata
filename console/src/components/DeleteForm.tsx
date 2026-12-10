import type { UseMutationResult } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Button } from './Button'
import { Card } from './Card'
import { ErrorMessage } from './ErrorMessage'
import { Icon } from './Icon'

/**
 * Deletes something once its slug is typed in. The API requires this for projects and
 * catalogs; the others ask for the same care here (a service account: its name).
 */
export function DeleteForm({
  noun,
  slug,
  remove,
  onDeleted,
  children,
}: {
  noun:
    | 'project'
    | 'catalog'
    | 'connection'
    | 'pipeline'
    | 'transformation'
    | 'job'
    | 'endpoint'
    | 'service account'
  slug: string
  remove: UseMutationResult<unknown, Error, string>
  onDeleted: () => void
  /** What the delete removes, shown above the confirmation. */
  children: ReactNode
}) {
  const [confirmSlug, setConfirmSlug] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    remove.mutate(confirmSlug, { onSuccess: onDeleted })
  }

  return (
    <Card as="form" tone="danger" onSubmit={onSubmit}>
      <h2>Delete {noun}</h2>
      {children}
      <label>
        <span>
          Type <code>{slug}</code> to confirm
        </span>
        <input
          autoComplete="off"
          value={confirmSlug}
          onChange={(event) => setConfirmSlug(event.target.value)}
        />
      </label>
      <ErrorMessage error={remove.error} />
      <Button
        type="submit"
        variant="danger"
        disabled={confirmSlug !== slug || remove.isPending}
      >
        <Icon name="delete" />
        {remove.isPending ? 'Deleting…' : `Delete ${noun}`}
      </Button>
    </Card>
  )
}
