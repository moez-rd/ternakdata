import type { UseMutationResult } from '@tanstack/react-query'
import { useState, type ComponentProps, type FormEvent, type ReactNode } from 'react'
import { toast } from '@/lib/toast'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Field, FieldInput, FieldLabel } from '@/components/ui/Field'

export type DeleteNoun =
  | 'project'
  | 'catalog'
  | 'namespace'
  | 'volume'
  | 'workspace'
  | 'connection'
  | 'ingestion'
  | 'transformation'
  | 'job'
  | 'share'
  | 'endpoint'
  | 'service account'

export interface DeleteProps {
  noun: DeleteNoun
  slug: string
  remove: UseMutationResult<unknown, Error, string>
  onDeleted: () => void
  /** What the delete removes, shown inside the confirmation dialog. */
  children: ReactNode
}

/**
 * Deletes a resource after confirmation in a Base UI AlertDialog where the user types its slug.
 * Renders a standalone danger trigger button without a separate danger card.
 */
export function DeleteForm(props: DeleteProps) {
  const [open, setOpen] = useState(false)
  return (
    <div className="mt-6">
      <Button type="button" variant="danger" onClick={() => setOpen(true)}>
        <Icon name="delete" />
        Delete {props.noun}
      </Button>
      <DeleteDialog {...props} open={open} onOpenChange={setOpen} />
    </div>
  )
}

/** The confirmation alone, opened by its caller, such as the Delete item of a detail page's menu. */
export function DeleteDialog({
  noun,
  slug,
  remove,
  onDeleted,
  children,
  open,
  onOpenChange: setOpen,
  finalFocus,
}: DeleteProps & {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Where focus goes once it closes, when not back to what opened it. */
  finalFocus?: ComponentProps<typeof AlertDialogContent>['finalFocus']
}) {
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
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>Delete {noun}</AlertDialogTitle>
        <div className="mb-4 text-muted">{children}</div>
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
  )
}
