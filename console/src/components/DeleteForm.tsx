import type { UseMutationResult } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { toast } from '@/lib/toast'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Field, FieldInput, FieldLabel } from '@/components/ui/Field'

/**
 * Deletes a resource after confirmation in a Base UI AlertDialog where the user types its slug.
 * Renders a standalone danger trigger button without a separate danger card.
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
    | 'volume'
    | 'workspace'
    | 'connection'
    | 'ingestion'
    | 'transformation'
    | 'job'
    | 'share'
    | 'endpoint'
    | 'service account'
  slug: string
  remove: UseMutationResult<unknown, Error, string>
  onDeleted: () => void
  /** What the delete removes, shown inside the confirmation dialog. */
  children: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [confirmSlug, setConfirmSlug] = useState('')

  function onOpenChange(next: boolean) {
    setOpen(next)
    if (!next) {
      setConfirmSlug('')
      remove.reset()
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    remove.mutate(confirmSlug, {
      onSuccess: () => {
        setOpen(false)
        toast.add({ title: `Deleted ${noun} ${slug}.` })
        onDeleted()
      },
    })
  }

  return (
    <div className="mt-6">
      <AlertDialog open={open} onOpenChange={onOpenChange}>
        <AlertDialogTrigger render={<Button type="button" variant="danger" />}>
          <Icon name="delete" />
          Delete {noun}
        </AlertDialogTrigger>
        <AlertDialogContent>
          <AlertDialogTitle>Delete {noun}</AlertDialogTitle>
          <div className="mb-4 text-sm text-muted">{children}</div>
          <form onSubmit={onSubmit}>
            <Field>
              <FieldLabel>
                Type <code>{slug}</code> to confirm
              </FieldLabel>
              <FieldInput
                autoComplete="off"
                autoFocus
                value={confirmSlug}
                onChange={(event) => setConfirmSlug(event.target.value)}
              />
            </Field>
            <ErrorMessage error={remove.error} />
            <AlertDialogActions>
              <AlertDialogClose render={<Button type="button" variant="quiet" />}>
                Cancel
              </AlertDialogClose>
              <Button
                type="submit"
                variant="danger"
                disabled={confirmSlug !== slug || remove.isPending}
              >
                <Icon name="delete" />
                {remove.isPending ? 'Deleting…' : `Delete ${noun}`}
              </Button>
            </AlertDialogActions>
          </form>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
