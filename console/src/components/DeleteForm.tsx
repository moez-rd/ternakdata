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
  | 'connection'
  | 'ingestion'
  | 'transformation'
  | 'job'
  | 'share'
  | 'endpoint'
  | 'service account'

export interface DeleteProps {
  noun: DeleteNoun
  /** What to type to confirm: its name. */
  name: string
  remove: UseMutationResult<unknown, Error, string>
  onDeleted: () => void
  /** What the delete removes, shown inside the confirmation dialog. */
  children: ReactNode
}

/** The confirmation dialog, opened by its caller, such as the Delete item of a detail page's menu. */
export function DeleteDialog({
  noun,
  name,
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
  const [typed, setTyped] = useState('')

  function onOpenChange(next: boolean) {
    setOpen(next)
    if (!next) {
      setTyped('')
      remove.reset()
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    remove.mutate(typed, {
      onSuccess: () => {
        setOpen(false)
        toast.add({ title: `Deleted ${noun} ${name}.` })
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
              {/* One span: a form label stacks its children. */}
              <span>
                Type <strong>{name}</strong> to confirm
              </span>
            </FieldLabel>
            <FieldInput
              autoComplete="off"
              autoFocus
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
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
              disabled={typed !== name || remove.isPending}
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
