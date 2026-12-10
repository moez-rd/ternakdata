import type { ReactNode } from 'react'
import { Icon } from '@/components/Icon'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'

/** Asks before a full refresh in a modal AlertDialog: it starts over what earlier runs built. */
export function FullRefreshNotice({
  open,
  children,
  disabled,
  onStart,
  onCancel,
}: {
  open: boolean
  children: ReactNode
  disabled: boolean
  onStart: () => void
  onCancel: () => void
}) {
  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          onCancel()
        }
      }}
    >
      <AlertDialogContent>
        <AlertDialogTitle className="flex items-center gap-2">
          <Icon name="warning" className="text-danger" />
          Full refresh
        </AlertDialogTitle>
        <div className="text-sm text-text">{children}</div>
        <AlertDialogActions>
          <AlertDialogClose render={<Button type="button" variant="quiet" />}>
            Cancel
          </AlertDialogClose>
          <Button type="button" disabled={disabled} onClick={onStart}>
            <Icon name="refresh" />
            Start full refresh
          </Button>
        </AlertDialogActions>
      </AlertDialogContent>
    </AlertDialog>
  )
}
