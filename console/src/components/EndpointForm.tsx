import { useState, type FormEvent } from 'react'
import type { Endpoint, EndpointParameter, ParameterType } from '../api/client'
import {
  fromDraft,
  PARAMETER_TYPES,
  parametersInSql,
  toDraft,
  type ParameterDraft,
} from '../lib/endpoints'
import { SLUG_PATTERN, slugify } from '../lib/slug'
import { Button } from './Button'
import { ErrorMessage } from './ErrorMessage'

export type EndpointValues = {
  display_name: string
  slug: string
  description: string
  sql: string
  parameters: EndpointParameter[]
  max_rows: number
}

const MAX_ROWS = 10_000

/**
 * An endpoint's settings, to create one or change one. Its slug never changes, so with
 * `endpoint` the form leaves out the slug and the display name, which has a form of its own.
 */
export function EndpointForm({
  endpoint,
  catalogs,
  pending,
  error,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  endpoint?: Endpoint
  /** The project's active catalogs, to show how to name tables. */
  catalogs: string[]
  pending: boolean
  error: unknown
  submitLabel: string
  onSubmit: (values: EndpointValues) => void
  onCancel?: () => void
}) {
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [description, setDescription] = useState(endpoint?.description ?? '')
  const [sql, setSql] = useState(endpoint?.sql ?? '')
  const [parameters, setParameters] = useState<ParameterDraft[]>(
    endpoint?.parameters.map(toDraft) ?? [],
  )
  const [maxRows, setMaxRows] = useState(endpoint?.max_rows ?? 1000)
  const slug = editedSlug ?? slugify(displayName)
  const declared = new Set(parameters.map((parameter) => parameter.name))
  const missing = parametersInSql(sql).filter((name) => !declared.has(name))

  function change(index: number, update: Partial<ParameterDraft>) {
    setParameters(parameters.map((p, i) => (i === index ? { ...p, ...update } : p)))
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSubmit({
      display_name: displayName,
      slug,
      description,
      sql,
      parameters: parameters.map(fromDraft),
      max_rows: maxRows,
    })
  }

  return (
    <form onSubmit={submit}>
      {!endpoint && (
        <>
          <label>
            Display name
            <input
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </label>
          <label>
            Slug
            <input
              required
              pattern={SLUG_PATTERN}
              value={slug}
              onChange={(event) => setEditedSlug(event.target.value)}
            />
            <small className="text-muted">
              In the endpoint's URL. 3 to 40 lowercase letters, digits or hyphens, starting with a
              letter. It cannot be changed later.
            </small>
          </label>
        </>
      )}
      <label className="max-w-none">
        Description
        <textarea
          rows={2}
          maxLength={2000}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
        <small className="text-muted">For its consumers: what it returns, and for what.</small>
      </label>
      <label className="max-w-none">
        SQL
        <textarea
          className="resize-y font-mono text-[0.9rem]"
          required
          rows={8}
          spellCheck={false}
          value={sql}
          placeholder={`SELECT * FROM ${catalogs[0] ?? 'catalog'}.namespace.table WHERE id = :id`}
          onChange={(event) => setSql(event.target.value)}
        />
        <small className="text-muted">
          One Spark SQL query that reads data, naming tables in full (
          <code>catalog.namespace.table</code>
          {catalogs.length > 0 && (
            <>
              , with{' '}
              {catalogs.map((catalog, index) => (
                <span key={catalog}>
                  {index > 0 && ', '}
                  <code>{catalog}</code>
                </span>
              ))}{' '}
              as the catalog
            </>
          )}
          ). Write <code>:name</code> for each value a caller gives: it is bound as a value, never
          pasted into the SQL.
        </small>
      </label>
      <fieldset>
        <legend>Parameters</legend>
        {parameters.length === 0 && <p className="text-muted">None: every call runs the same query.</p>}
        {parameters.map((parameter, index) => (
          <fieldset
            key={index}
            className="flex flex-wrap items-end gap-3 [&_label]:mb-0"
          >
            <label>
              Name
              <input
                required
                pattern="[a-z_][a-z0-9_]*"
                maxLength={63}
                value={parameter.name}
                onChange={(event) => change(index, { name: event.target.value })}
              />
            </label>
            <label>
              Type
              <select
                value={parameter.type}
                onChange={(event) => change(index, { type: event.target.value as ParameterType })}
              >
                {PARAMETER_TYPES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Default
              <input
                value={parameter.default}
                placeholder="none: the caller must give it"
                onChange={(event) => change(index, { default: event.target.value })}
              />
            </label>
            <label>
              Description
              <input
                maxLength={500}
                value={parameter.description}
                onChange={(event) => change(index, { description: event.target.value })}
              />
            </label>
            <Button
              type="button"
              variant="quiet"
              onClick={() => setParameters(parameters.filter((_, i) => i !== index))}
            >
              Remove
            </Button>
          </fieldset>
        ))}
        <div className="mb-2 flex items-center gap-4">
          <Button
            type="button"
            variant="quiet"
            disabled={parameters.length >= 20}
            onClick={() =>
              setParameters([
                ...parameters,
                { name: '', type: 'string', default: '', description: '' },
              ])
            }
          >
            Add a parameter
          </Button>
          {missing.length > 0 && (
            <Button
              type="button"
              variant="quiet"
              onClick={() =>
                setParameters([
                  ...parameters,
                  ...missing.map((name) => ({
                    name,
                    type: 'string' as const,
                    default: '',
                    description: '',
                  })),
                ])
              }
            >
              Add {missing.map((name) => `:${name}`).join(', ')} from the query
            </Button>
          )}
        </div>
      </fieldset>
      <label>
        Most rows per call
        <input
          type="number"
          required
          min={1}
          max={MAX_ROWS}
          value={maxRows}
          onChange={(event) => setMaxRows(Number(event.target.value))}
        />
        <small className="text-muted">
          At most {MAX_ROWS.toLocaleString()}. A caller may ask for fewer, never more.
        </small>
      </label>
      <ErrorMessage error={error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={pending}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="quiet" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}
