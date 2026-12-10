import { useState, type FormEvent } from 'react'
import type { EndpointParameter } from '@/api/client'
import { endpointDataUrl, useCallEndpoint } from '@/api/endpoints'
import { curlCommand, typeLabel } from '@/lib/endpoints'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Select } from '@/components/ui/Select'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { ResultTable } from '@/components/ResultTable'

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
      <Card as="form" onSubmit={submit}>
        <h2>Call it</h2>
        {parameters.length === 0 && <p className="text-muted">It takes no parameters.</p>}
        {parameters.map((parameter) => (
          <label key={parameter.name}>
            <span>
              <code>{parameter.name}</code>{' '}
              <small className="text-muted">{typeLabel(parameter.type)}</small>
            </span>
            <ValueInput
              parameter={parameter}
              value={values[parameter.name] ?? ''}
              onChange={(value) => setValues({ ...values, [parameter.name]: value })}
            />
            <small className="text-muted">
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
        <div className="mb-2 flex items-center gap-4">
          <Button type="submit" disabled={call.isPending}>
            <Icon name="play" />
            {call.isPending ? 'Calling…' : 'Call'}
          </Button>
          <a href={csvUrl} target="_blank" rel="noreferrer">
            Open as CSV
          </a>
        </div>
        <h3>From elsewhere</h3>
        <p className="text-muted">
          With a service account's token from Ternakdata, or a token from the identity provider. Add{' '}
          <code>format=csv</code> for CSV.
        </p>
        <pre className="mb-4 max-h-[50vh] overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere">
          {curlCommand(url)}
        </pre>
      </Card>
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
        <Select
          value={value}
          onValueChange={onChange}
          options={[
            { value: '', label: fallback === undefined ? 'Pick one' : `Default (${fallback})` },
            { value: 'true', label: 'true' },
            { value: 'false', label: 'false' },
          ]}
        />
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
