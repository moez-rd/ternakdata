import { useId, useState, type ComponentPropsWithoutRef, type FormEvent, type ReactNode } from 'react'
import { Field as BaseField } from '@base-ui/react/field'
import { Fieldset as BaseFieldset } from '@base-ui/react/fieldset'
import { cn } from '@/lib/cn'

/**
 * One field of a form: the label, hint and error of the control in it (an `Input`, a
 * `Select`, ...). The label sits above; under the control goes the hint, or after a submit
 * what is wrong. The browser's checks (`required`, `pattern`, ...) find most errors; `error`
 * is for what the API or the page found.
 */
export function Field({
  label,
  hint,
  error,
  optional = false,
  disabled,
  className,
  children,
}: {
  label: ReactNode
  hint?: ReactNode
  error?: string | null
  /** Marks it "optional": only such fields are marked. */
  optional?: boolean
  disabled?: boolean
  className?: string
  children: ReactNode
}) {
  const [problem, setProblem] = useState<string | null>(null)
  const message = problem ?? error

  function onInvalid(event: FormEvent<HTMLElement>) {
    // The message goes under the field, not in the browser's bubble, so focus is ours to move.
    event.preventDefault()
    const control = event.target as HTMLInputElement
    setProblem(problemOf(control, label))
    if (control.form?.querySelector('input:invalid, textarea:invalid') === control) {
      control.focus()
    }
  }

  return (
    <BaseField.Root
      disabled={disabled}
      invalid={Boolean(message)}
      className={cn('flex min-w-0 flex-col gap-1', className)}
      onInvalid={onInvalid}
      onInput={() => setProblem(null)}
    >
      <BaseField.Label className="font-medium text-text">
        {label}
        {optional && <span className="font-normal text-muted"> optional</span>}
      </BaseField.Label>
      {children}
      {message ? (
        <BaseField.Error match className="text-sm text-danger">
          {message}
        </BaseField.Error>
      ) : (
        hint && (
          <BaseField.Description className="m-0 text-sm text-muted">{hint}</BaseField.Description>
        )
      )}
    </BaseField.Root>
  )
}

/** Short, related fields side by side; one under another on a phone. */
export function FieldRow({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn('grid gap-4 sm:grid-cols-2', className)}>{children}</div>
}

/** Fields, or choices, under one `legend`; `error` is what is wrong with all of them. */
export function Fieldset({
  legend,
  hint,
  error,
  className,
  children,
  ...props
}: Omit<ComponentPropsWithoutRef<typeof BaseFieldset.Root>, 'className'> & {
  legend: ReactNode
  hint?: ReactNode
  error?: string | null
  className?: string
}) {
  const errorId = useId()
  return (
    <BaseFieldset.Root
      className={cn('m-0 flex min-w-0 flex-col gap-4 border-0 p-0 [&>button]:self-start', className)}
      aria-describedby={error ? errorId : undefined}
      data-error={error ? '' : undefined}
      {...props}
    >
      <div>
        <BaseFieldset.Legend className="font-semibold text-text">{legend}</BaseFieldset.Legend>
        {hint && <p className="m-0 text-sm text-muted">{hint}</p>}
      </div>
      {children}
      {error && (
        <p id={errorId} className="m-0 text-sm text-danger">
          {error}
        </p>
      )}
    </BaseFieldset.Root>
  )
}

/** What is wrong with a control, in the form's words: its `title` says what its pattern takes. */
function problemOf(control: HTMLInputElement, label: ReactNode): string {
  if (control.validity.valueMissing) {
    if (typeof label !== 'string') {
      return 'Fill in this field.'
    }
    // "Display name" reads "display name" in a sentence; "TLS" and "ID" stay.
    const name = /^[A-Z][a-z]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label
    return `Enter the ${name}.`
  }
  if (control.validity.patternMismatch && control.title) {
    return control.title
  }
  return control.validationMessage
}
