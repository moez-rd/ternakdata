import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'

/** A write-only secret: typed, sent, never shown. */
export function SecretField({
  label,
  required,
  value,
  onChange,
  hint,
}: {
  label: string
  required: boolean
  value: string
  onChange: (value: string) => void
  hint: string
}) {
  return (
    <Field label={label} hint={hint} optional={!required}>
      <Input
        required={required}
        type="password"
        autoComplete="new-password"
        maxLength={5000}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </Field>
  )
}
