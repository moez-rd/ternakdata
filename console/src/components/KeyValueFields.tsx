import { useState, type ReactNode } from 'react'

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
        <div className="actions" key={index}>
          <label className="inline">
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
          <label className="inline">
            Value
            <input
              maxLength={1000}
              value={text}
              onChange={(event) =>
                update(rows.map((row, i) => (i === index ? [row[0], event.target.value] : row)))
              }
            />
          </label>
          <button
            type="button"
            className="button-quiet"
            onClick={() => update(rows.filter((_, i) => i !== index))}
          >
            Remove
          </button>
        </div>
      ))}
      <button type="button" className="button-quiet" onClick={() => setRows([...rows, ['', '']])}>
        Add
      </button>
      {hint && <small className="muted"> {hint}</small>}
    </fieldset>
  )
}
