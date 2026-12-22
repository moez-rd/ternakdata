import type { FormEvent, ReactNode } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Button } from '@/components/ui/Button'
import { DialogActions, DialogClose } from '@/components/ui/Dialog'

/** A dialog's form: its fields, the error of the last try, then Cancel and the submit button. */
export function DialogForm({
  submit,
  pending,
  isPending,
  error,
  disabled,
  onSubmit,
  children,
}: {
  submit: string
  /** The button's label while it runs: "Creating…". */
  pending: string
  isPending: boolean
  error: Error | null
  disabled?: boolean
  onSubmit: () => void
  children: ReactNode
}) {
  function handle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    // The dialog may open from another form, whose submit this is not.
    event.stopPropagation()
    onSubmit()
  }
  return (
    <form className="flex flex-col gap-4 [&>*]:m-0" onSubmit={handle}>
      {children}
      <ErrorMessage error={error} />
      <DialogActions>
        <DialogClose render={<Button type="button" variant="quiet" />}>Cancel</DialogClose>
        <Button type="submit" disabled={disabled || isPending}>
          {isPending ? pending : submit}
        </Button>
      </DialogActions>
    </form>
  )
}
