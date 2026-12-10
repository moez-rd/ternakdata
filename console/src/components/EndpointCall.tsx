import { useState, type FormEvent } from 'react'
import type { EndpointParameter } from '../api/client'
import { endpointDataUrl, useCallEndpoint } from '../api/endpoints'
import { curlCommand, typeLabel } from '../lib/endpoints'
import { ErrorMessage } from './ErrorMessage'
import { Icon } from './Icon'
import { ResultTable } from './ResultTable'

/**
 * Calls an endpoint from the console with values for its parameters, and shows how to
 * call it from elsewhere: its URL, as JSON or CSV, and a curl command.
 */
export function EndpointCall({
  project,
  slug,
  parameters,
  maxRows,
}: {
  project: string
  slug: string
  parameters: EndpointParameter[]
  maxRows: number
}) {
  const call = useCallEndpoint(project, slug)
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(parameters.map((parameter) => [parameter.name, ''])),
  )
  const [limit, setLimit] = useState('')
  const asked = { values, limit: limit === '' ? undefined : Number(limit) }
  const url = window.location.origin + endpointDataUrl(project, slug, asked)
  const csvUrl =
    window.location.origin + endpointDataUrl(project, slug, { ...asked, format: 'csv' })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    call.mutate(asked)
  }

  return (
    <>
      <form className="card" onSubmit={submit}>
        <h2>Call it</h2>
        {parameters.length === 0 && <p className="muted">It takes no parameters.</p>}
        {parameters.map((parameter) => (
          <label key={parameter.name}>
            <span>
              <code>{parameter.name}</code>{' '}
              <small className="muted">{typeLabel(parameter.type)}</small>
            </span>
            <ValueInput
              parameter={parameter}
              value={values[parameter.name] ?? ''}
              onChange={(value) => setValues({ ...values, [parameter.name]: value })}
            />
            <small className="muted">
              {parameter.description}
              {parameter.description && ' '}
              {parameter.default === null || parameter.default === undefined
                ? 'Required.'
                : `Empty: ${parameter.default}.`}
            </small>
          </label>
        ))}
        <label>
          Rows
          <input
            type="number"
            min={1}
            max={maxRows}
            value={limit}
            placeholder={`up to ${maxRows.toLocaleString()}`}
            onChange={(event) => setLimit(event.target.value)}
          />
        </label>
        <ErrorMessage error={call.error} />
        <div className="actions">
          <button type="submit" disabled={call.isPending}>
            <Icon name="play" />
            {call.isPending ? 'Calling…' : 'Call'}
          </button>
          <a href={csvUrl} target="_blank" rel="noreferrer">
            Open as CSV
          </a>
        </div>
        <h3>From elsewhere</h3>
        <p className="muted">
          With a service account's token from Ternakdata, or a token from the identity provider. Add{' '}
          <code>format=csv</code> for CSV.
        </p>
        <pre className="log">{curlCommand(url)}</pre>
      </form>
      {call.data && !call.isPending && (
        <ResultTable
          result={call.data}
          whenTruncated={`Ask for more rows, up to ${maxRows.toLocaleString()}, or narrow the call.`}
        />
      )}
    </>
  )
}

function ValueInput({
  parameter,
  value,
  onChange,
}: {
  parameter: EndpointParameter
  value: string
  onChange: (value: string) => void
}) {
  const fallback = parameter.default ?? undefined
  switch (parameter.type) {
    case 'boolean':
      return (
        <select value={value} onChange={(event) => onChange(event.target.value)}>
          <option value="">{fallback === undefined ? 'Pick one' : `Default (${fallback})`}</option>
          <option value="true">true</option>
          <option value="false">false</option>
        </select>
      )
    case 'date':
      return <input type="date" value={value} onChange={(event) => onChange(event.target.value)} />
    case 'integer':
    case 'number':
      return (
        <input
          inputMode={parameter.type === 'integer' ? 'numeric' : 'decimal'}
          value={value}
          placeholder={fallback}
          onChange={(event) => onChange(event.target.value)}
        />
      )
    default:
      return (
        <input
          value={value}
          placeholder={fallback}
          onChange={(event) => onChange(event.target.value)}
        />
      )
  }
}
