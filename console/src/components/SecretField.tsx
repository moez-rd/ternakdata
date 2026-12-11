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
    <label>
      {label}
      <input
        required={required}
        type="password"
        autoComplete="new-password"
        maxLength={5000}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      <small className="text-muted">{hint}</small>
    </label>
  )
}
