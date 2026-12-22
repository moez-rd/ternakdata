import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { Field, Fieldset } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'

/**
 * Edits name and value pairs, such as HTTP headers or query parameters. Keeps its own rows,
 * so a pair being typed (or two with the same name for a moment) is not lost; reports the
 * complete pairs.
 */
export function KeyValueFields({
  legend,
  value,
  onChange,
  namePattern,
  hint,
}: {
  legend: string
  value: Record<string, string>
  onChange: (value: Record<string, string>) => void
  namePattern?: string
  hint?: ReactNode
}) {
  const [rows, setRows] = useState(() => Object.entries(value))

  function update(next: [string, string][]) {
    setRows(next)
    onChange(Object.fromEntries(next.filter(([name]) => name.trim() !== '')))
  }

  return (
    <Fieldset legend={legend} hint={hint}>
      {rows.map(([name, text], index) => (
        <div className="flex items-end gap-3" key={index}>
          <Field label="Name" className="flex-1">
            <Input
              required
              pattern={namePattern}
              maxLength={100}
              value={name}
              onChange={(event) =>
                update(rows.map((row, i) => (i === index ? [event.target.value, row[1]] : row)))
              }
            />
          </Field>
          <Field label="Value" className="flex-1">
            <Input
              maxLength={1000}
              value={text}
              onChange={(event) =>
                update(rows.map((row, i) => (i === index ? [row[0], event.target.value] : row)))
              }
            />
          </Field>
          <Button
            type="button"
            variant="quiet"
            onClick={() => update(rows.filter((_, i) => i !== index))}
          >
            Remove
          </Button>
        </div>
      ))}
      <Button type="button" variant="quiet" onClick={() => setRows([...rows, ['', '']])}>
        Add
      </Button>
    </Fieldset>
  )
}
