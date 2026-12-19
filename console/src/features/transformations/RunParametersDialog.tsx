import { useState } from 'react'
import type { PythonParameter } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { ParameterFields } from '@/features/transformations/ParameterFields'
import { initialValues, type ParameterValues } from '@/features/transformations/parameters'

/** Starts a run of a Python transformation with values for its parameters. */
export function RunParametersDialog({
  label,
  parameters,
  open,
  onOpenChange,
  pending,
  error,
  onRun,
}: {
  /** The transformation's display name. */
  label: string
  parameters: PythonParameter[]
  open: boolean
  onOpenChange: (open: boolean) => void
  pending: boolean
  error: Error | null
  onRun: (values: ParameterValues) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={`Run ${label}`}
        description="The values the code reads as ternakdata.parameters. Empty ones take their default."
      >
        {/* Fresh values, from the defaults, each time it opens. */}
        {open && (
          <ParametersForm parameters={parameters} pending={pending} error={error} onRun={onRun} />
        )}
      </DialogContent>
    </Dialog>
  )
}

function ParametersForm({
  parameters,
  pending,
  error,
  onRun,
}: {
  parameters: PythonParameter[]
  pending: boolean
  error: Error | null
  onRun: (values: ParameterValues) => void
}) {
  const [values, setValues] = useState(() => initialValues(parameters))
  return (
    <DialogForm submit="Run" pending="Starting…" error={error} isPending={pending} onSubmit={() => onRun(values)}>
      <ParameterFields parameters={parameters} values={values} onChange={setValues} />
    </DialogForm>
  )
}
