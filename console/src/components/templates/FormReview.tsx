import { FormSection } from '@/components/templates/FormPage'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Properties, Property } from '@/components/ui/Properties'
import { cn } from '@/lib/cn'

/** The card with an object's display name, in the Review step and on the edit page. */
export function NameSection({
  value,
  hint,
  error,
  onChange,
}: {
  value: string
  hint?: string
  /** What the API said about the name. */
  error: string | null
  onChange: (name: string) => void
}) {
  return (
    <FormSection title="General">
      <Field label="Display name" error={error} hint={hint}>
        <Input
          required
          maxLength={100}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      </Field>
    </FormSection>
  )
}

/** What was chosen in one step. */
export interface SummaryPart {
  title: string
  pairs: { label: string; text: string }[]
}

/** The card with all that was chosen, one part per step, and a way back to each. */
export function SummarySection({
  parts,
  onEdit,
}: {
  parts: SummaryPart[]
  /** Goes to the step of that index. */
  onEdit: (step: number) => void
}) {
  return (
    <FormSection title="Summary">
      {parts.map(({ title, pairs }, index) => (
        <div
          key={title}
          className={cn(
            'flex items-start justify-between gap-4',
            index > 0 && 'border-t border-border pt-4',
          )}
        >
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <h3 className="m-0">{title}</h3>
            <Properties columns={2}>
              {pairs.map(({ label, text }) => (
                <Property key={label} label={label}>
                  {text}
                </Property>
              ))}
            </Properties>
          </div>
          <Button
            type="button"
            variant="link"
            aria-label={`Edit ${title.toLowerCase()}`}
            onClick={() => onEdit(index)}
          >
            Edit
          </Button>
        </div>
      ))}
    </FormSection>
  )
}
