import { useState } from 'react'
import type { Backups, CheckReads } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { RadioCards, type RadioCard } from '@/components/ui/RadioCards'
import { useAskForCheck } from '@/features/backups/api'
import { defaultReads } from '@/features/backups/backups'
import { toast } from '@/lib/toast'

const READS: RadioCard<CheckReads>[] = [
  {
    value: 'structure',
    title: 'Files',
    hint: 'Every file that a backup needs is there, in its size. Downloads little.',
  },
  {
    value: 'all',
    title: 'All data',
    hint: 'Also reads every file, to find changed ones. Downloads all backups once: it can take hours, and some providers charge for it.',
  },
]

export function CheckBackupsDialog({
  open,
  onOpenChange,
  backups,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  backups: Backups
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Check backups"
        description={
          backups.damage
            ? 'Only a check of all data can say that the damage is gone.'
            : 'Looks for damage at the destination. It changes nothing there.'
        }
      >
        <CheckForm initial={defaultReads(backups)} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  )
}

/** Apart from the dialog, so that it starts anew each time that one opens. */
function CheckForm({ initial, onDone }: { initial: CheckReads; onDone: () => void }) {
  const [reads, setReads] = useState(initial)
  const ask = useAskForCheck()
  return (
    <DialogForm
      submit="Start check"
      pending="Starting…"
      isPending={ask.isPending}
      error={ask.error}
      onSubmit={() =>
        ask.mutate(reads, {
          onSuccess: () => {
            onDone()
            toast.add({ type: 'info', title: 'Check asked for. It starts in a few seconds.' })
          },
        })
      }
    >
      <RadioCards
        label="What to check"
        columns={2}
        value={reads}
        onValueChange={setReads}
        options={READS}
      />
      <p className="text-sm text-muted">
        No backup is made while a check runs. One that is due is made after it.
      </p>
    </DialogForm>
  )
}
