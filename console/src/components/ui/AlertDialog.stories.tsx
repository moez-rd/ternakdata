import preview from '#.storybook/preview'
import { buttonStyles } from '@/lib/styles'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
  AlertDialogTrigger,
} from './AlertDialog'

const meta = preview.meta({
  component: AlertDialog,
  render: (args) => (
    <AlertDialog {...args}>
      <AlertDialogTrigger className={buttonStyles('danger')}>Delete project</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Delete project sales?</AlertDialogTitle>
        <AlertDialogDescription>
          Removes its catalogs, tables and runs. This cannot be undone.
        </AlertDialogDescription>
        <AlertDialogActions>
          <AlertDialogClose className={buttonStyles('quiet')}>Cancel</AlertDialogClose>
          <AlertDialogClose className={buttonStyles('danger')}>Delete</AlertDialogClose>
        </AlertDialogActions>
      </AlertDialogContent>
    </AlertDialog>
  ),
})

export const Closed = meta.story()

export const Open = meta.story({ args: { defaultOpen: true } })
