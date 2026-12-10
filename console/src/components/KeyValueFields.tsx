import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'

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
    <fieldset>
      <legend>{legend}</legend>
      {rows.map(([name, text], index) => (
        <div className="mb-2 flex items-center gap-4" key={index}>
          <label className="m-0 flex-row items-center gap-2">
            Name
            <input
              required
              pattern={namePattern}
              maxLength={100}
              value={name}
              onChange={(event) =>
                update(rows.map((row, i) => (i === index ? [event.target.value, row[1]] : row)))
              }
            />
          </label>
          <label className="m-0 flex-row items-center gap-2">
            Value
            <input
              maxLength={1000}
              value={text}
              onChange={(event) =>
                update(rows.map((row, i) => (i === index ? [row[0], event.target.value] : row)))
              }
            />
          </label>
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
      {hint && <small className="text-muted"> {hint}</small>}
    </fieldset>
  )
}
