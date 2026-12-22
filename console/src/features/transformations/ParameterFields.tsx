import type { PythonParameter } from '@/api/client'
import { Checkbox } from '@/components/ui/Checkbox'
import type { ParameterValue, ParameterValues } from '@/features/transformations/parameters'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'

/** An input per parameter of a Python transformation, as its type asks. */
export function ParameterFields({
  parameters,
  values,
  onChange,
}: {
  parameters: PythonParameter[]
  values: ParameterValues
  onChange: (values: ParameterValues) => void
}) {
  function set(name: string, value: ParameterValue | undefined) {
    const next = { ...values }
    if (value === undefined) {
      delete next[name]
    } else {
      next[name] = value
    }
    onChange(next)
  }

  return parameters.map((parameter) => {
    const value = values[parameter.name]
    if (parameter.type === 'boolean') {
      return (
        <div key={parameter.name}>
          <Checkbox checked={value === true} onCheckedChange={(checked) => set(parameter.name, checked)}>
            <code>{parameter.name}</code>
          </Checkbox>
          <p className="m-0 text-sm text-muted">{parameter.description}</p>
        </div>
      )
    }
    const numeric = parameter.type === 'integer' || parameter.type === 'number'
    return (
      <Field key={parameter.name} label={parameter.name} hint={parameter.description}>
        <Input
          required={parameter.default === null || parameter.default === undefined}
          type={parameter.type === 'date' ? 'date' : numeric ? 'number' : 'text'}
          step={parameter.type === 'integer' ? 1 : parameter.type === 'number' ? 'any' : undefined}
          value={value === undefined ? '' : String(value)}
          placeholder={parameter.default ?? undefined}
          onChange={(event) => {
            const text = event.target.value
            set(parameter.name, text === '' ? undefined : numeric ? Number(text) : text)
          }}
        />
      </Field>
    )
  })
}
