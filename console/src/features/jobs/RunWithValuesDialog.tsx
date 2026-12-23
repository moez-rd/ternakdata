import { useState } from 'react'
import type { JobRunRequest, ScriptParameter } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { Field } from '@/components/ui/Field'
import { ParameterValueInput } from '@/features/jobs/JobFields'
import { draftOf, runRequestOf, valueProblem } from '@/features/jobs/jobForm'
import { typeLabel } from '@/features/sharing/endpoints'

interface RunFormProps {
  parameters: ScriptParameter[]
  pending: boolean
  error: Error | null
  onRun: (request: JobRunRequest) => void
}

/** Starts one run of a job with other values for its parameters. */
export function RunWithValuesDialog({
  open,
  onOpenChange,
  ...form
}: RunFormProps & {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Run with other values"
        description="Only for this run. The job keeps its own values."
      >
        {/* The job's values again each time it opens. */}
        {open && <RunForm {...form} />}
      </DialogContent>
    </Dialog>
  )
}

function RunForm({ parameters, pending, error, onRun }: RunFormProps) {
  const [drafts, setDrafts] = useState(() => parameters.map(draftOf))
  const [checked, setChecked] = useState(false)
  return (
    <DialogForm
      submit="Run"
      pending="Starting…"
      error={error}
      isPending={pending}
      onSubmit={() => {
        setChecked(true)
        if (!drafts.some(valueProblem)) {
          onRun(runRequestOf(drafts))
        }
      }}
    >
      {drafts.map((draft, index) => (
        <Field
          key={draft.name}
          label={draft.name}
          hint={typeLabel(draft.type)}
          error={checked ? valueProblem(draft) : undefined}
        >
          <ParameterValueInput
            parameter={draft}
            onChange={(value) =>
              setDrafts(drafts.map((other, i) => (i === index ? { ...draft, value } : other)))
            }
          />
        </Field>
      ))}
    </DialogForm>
  )
}
