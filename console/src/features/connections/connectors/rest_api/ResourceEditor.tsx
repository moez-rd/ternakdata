import { useState } from 'react'
import type { SourceConnector, Paginator, RestResource, Sample } from '@/api/client'
import { useSampleItem } from '@/features/connections/api'
import { can } from '@/features/connections/api'
import { newPaginator, newResource, parentOf, resourceProblem } from '@/features/connections/connectors/rest_api/resources'
import type { SourceFieldsProps } from '@/features/connections/connectors/types'
import { modeOptions } from '@/features/connections/modes'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Checkbox'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@/components/ui/Collapsible'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { KeyValueFields } from '@/components/KeyValueFields'
import { Field, Fieldset } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'

const PAGINATORS: { value: Paginator['type']; label: string }[] = [
  { value: 'auto', label: 'Detect it' },
  { value: 'single_page', label: 'One page only' },
  { value: 'json_link', label: 'Next page URL in the body' },
  { value: 'header_link', label: 'Next page in the Link header' },
  { value: 'offset', label: 'Offset and limit' },
  { value: 'page_number', label: 'Page number' },
  { value: 'cursor', label: 'Cursor in the body' },
]

/** A SQL identifier, as tables and primary key columns are named. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'
/** Where a value is in a JSON body, as dots: data, meta.next. */
const JSON_PATH_PATTERN = '[A-Za-z0-9_$\\-]+(\\.[A-Za-z0-9_$\\-]+)*'

/**
 * The resources of a REST API to copy, one card each: an endpoint, how it pages, and how
 * its rows land. Owners can try each one against the API before saving.
 */
export function ResourceEditor({
  connector,
  project,
  connection,
  source,
  onChange: onSourceChange,
}: SourceFieldsProps) {
  const value = (source.resources ?? []) as RestResource[]
  const onChange = (resources: RestResource[]) => onSourceChange({ ...source, resources })
  // Keys that follow the cards when one is removed, as their names may be blank or repeated.
  const [keys, setKeys] = useState(() => value.map(() => crypto.randomUUID()))

  return (
    <>
      {value.map((resource, index) => (
        <ResourceCard
          key={keys[index]}
          connector={connector}
          project={project}
          connection={connection}
          resource={resource}
          all={value}
          onChange={(changed) => onChange(value.map((r, i) => (i === index ? changed : r)))}
          onRemove={() => {
            setKeys(keys.filter((_, i) => i !== index))
            onChange(value.filter((_, i) => i !== index))
          }}
        />
      ))}
      <Button
        type="button"
        variant="quiet"
        onClick={() => {
          setKeys([...keys, crypto.randomUUID()])
          onChange([...value, newResource()])
        }}
      >
        Add resource
      </Button>
    </>
  )
}

function ResourceCard({
  connector,
  project,
  connection,
  resource,
  all,
  onChange,
  onRemove,
}: {
  connector: SourceConnector
  project: string
  connection: string
  resource: RestResource
  all: RestResource[]
  onChange: (resource: RestResource) => void
  onRemove: () => void
}) {
  const set = (change: Partial<RestResource>) => onChange({ ...resource, ...change })
  const [primaryKey, setPrimaryKey] = useState(resource.primary_key.join(', '))
  const parent = parentOf(resource)
  const problem = resource.name ? resourceProblem(resource, all) : null
  const incremental =
    can(connector, 'incremental') && resource.mode !== 'replace' && parent === null

  return (
    <Fieldset
      legend={resource.name || 'New resource'}
      className="rounded-md border border-border p-4"
    >
      <Field
        label="Name"
        hint="The table it is copied into."
      >
        <Input
          required
          pattern={IDENTIFIER_PATTERN}
          maxLength={63}
          placeholder="orders"
          value={resource.name}
          onChange={(event) => set({ name: event.target.value })}
        />
      </Field>
      <Field
        label="Path"
        hint={
          <>
            Under the base URL. A child resource reads one request per row of its parent, with the
            parent's field in the path: <code>orders/{'{orders.id}'}/items</code>.
            {parent && (
            <>
            {' '}
            Child of <code>{parent}</code>.
            </>
            )}
          </>
        }
      >
        <Input
          required
          maxLength={500}
          placeholder="orders"
          value={resource.path}
          onChange={(event) => {
            const path = event.target.value
            // A child reads its parent's rows, not its own: no cursor.
            const child = parentOf({ ...resource, path }) !== null
            set(child ? { path, cursor: null } : { path })
          }}
        />
      </Field>
      <Field
        label="Data selector"
        optional
        hint={
          <>
            Where the rows are in the answer, such as <code>data</code> or <code>result.items</code>.
            Empty: found from the answer.
          </>
        }
      >
        <Input
          pattern={JSON_PATH_PATTERN}
          maxLength={200}
          placeholder="data"
          value={resource.data_selector ?? ''}
          onChange={(event) => set({ data_selector: event.target.value || null })}
        />
      </Field>
      <Field label="Mode">
        <Select
          value={resource.mode}
          onValueChange={(mode) => set(mode === 'replace' ? { mode, cursor: null } : { mode })}
          options={modeOptions(connector.capabilities)}
        />
      </Field>
      <Field
        label="Primary key"
        optional={resource.mode !== 'merge'}
        hint="Columns, by commas. Merge needs it."
      >
        <Input
          required={resource.mode === 'merge'}
          pattern={`${IDENTIFIER_PATTERN}(\\s*,\\s*${IDENTIFIER_PATTERN})*`}
          placeholder="id"
          value={primaryKey}
          onChange={(event) => {
            setPrimaryKey(event.target.value)
            const columns = event.target.value.split(',').map((column) => column.trim())
            set({ primary_key: columns.filter((column) => column !== '') })
          }}
        />
      </Field>
      {incremental && <IncrementalFields resource={resource} onChange={set} />}
      <PaginatorFields
        paginator={resource.paginator ?? { type: 'auto' }}
        onChange={(paginator) => set({ paginator })}
      />
      <Collapsible>
        <CollapsibleTrigger className="mb-2 text-sm font-medium text-muted hover:text-text">
          <Icon name="chevron-right" className="transition-transform [[data-panel-open]_&]:rotate-90" />
          Advanced
        </CollapsibleTrigger>
        <CollapsiblePanel className="flex flex-col gap-4">
          <KeyValueFields
            legend="Query parameters"
            value={resource.params}
            onChange={(params) => set({ params })}
            hint="Sent with every request, such as status=paid."
          />
          <Field
            label="Nesting"
            hint={
              <>
                A list in each row, such as <code>lines</code>, becomes the child table{' '}
                <code>{resource.name || 'resource'}__lines</code>.
              </>
            }
          >
            <Select
              value={String(resource.max_nesting)}
              onValueChange={(val) => set({ max_nesting: Number(val) })}
              options={[
                { value: '0', label: '0: nested lists stay as JSON text' },
                { value: '1', label: '1: one level of child tables' },
                { value: '2', label: '2 levels' },
                { value: '3', label: '3 levels' },
              ]}
            />
          </Field>
        </CollapsiblePanel>
      </Collapsible>
      {problem && <p className="m-0 text-sm text-danger">{problem}</p>}
      {can(connector, 'sample') && (
        <TryResource
          project={project}
          connection={connection}
          resource={resource}
          parent={all.find((other) => other.name === parent) ?? null}
          onSelector={(data_selector) => set({ data_selector })}
        />
      )}
      <Button type="button" variant="quiet" onClick={onRemove}>
        Remove resource
      </Button>
    </Fieldset>
  )
}

function IncrementalFields({
  resource,
  onChange,
}: {
  resource: RestResource
  onChange: (change: Partial<RestResource>) => void
}) {
  const cursor = resource.cursor

  return (
    <>
      <Checkbox
        checked={cursor != null}
        onCheckedChange={(checked) =>
          onChange({
            cursor: checked
              ? { field: 'updated_at', param: 'updated_since', initial_value: '' }
              : null,
          })
        }
      >
        Ask only for rows changed since the last run
      </Checkbox>
      {cursor && (
        <>
          <Field
            label="Field"
            hint="Of each row, growing when it changes."
          >
            <Input
              required
              pattern={JSON_PATH_PATTERN}
              maxLength={200}
              value={cursor.field}
              onChange={(event) => onChange({ cursor: { ...cursor, field: event.target.value } })}
            />
          </Field>
          <Field
            label="Query parameter"
            hint="The last run's highest value goes in it."
          >
            <Input
              required
              maxLength={100}
              value={cursor.param}
              onChange={(event) => onChange({ cursor: { ...cursor, param: event.target.value } })}
            />
          </Field>
          <Field
            label="First value"
            hint="Sent on the first run."
          >
            <Input
              required
              maxLength={100}
              placeholder="2026-01-01T00:00:00Z"
              value={cursor.initial_value}
              onChange={(event) =>
                onChange({ cursor: { ...cursor, initial_value: event.target.value } })
              }
            />
          </Field>
        </>
      )}
    </>
  )
}

function PaginatorFields({
  paginator,
  onChange,
}: {
  paginator: Paginator
  onChange: (paginator: Paginator) => void
}) {
  const set = (change: Partial<Paginator>) => onChange({ ...paginator, ...change } as Paginator)

  return (
    <>
      <Field label="Pages">
        <Select
          value={paginator.type}
          onValueChange={(type) => onChange(newPaginator(type))}
          options={PAGINATORS}
        />
      </Field>
      {paginator.type === 'json_link' && (
        <PathField
          label="Next URL at"
          value={paginator.next_url_path}
          onChange={(next_url_path) => set({ next_url_path })}
        />
      )}
      {paginator.type === 'offset' && (
        <>
          <NumberField
            label="Rows per page"
            min={1}
            max={10000}
            value={paginator.limit}
            onChange={(limit) => set({ limit })}
          />
          <ParamField
            label="Offset parameter"
            value={paginator.offset_param}
            onChange={(offset_param) => set({ offset_param })}
          />
          <ParamField
            label="Limit parameter"
            value={paginator.limit_param}
            onChange={(limit_param) => set({ limit_param })}
          />
          <TotalField value={paginator.total_path} onChange={(total_path) => set({ total_path })} />
        </>
      )}
      {paginator.type === 'page_number' && (
        <>
          <ParamField
            label="Page parameter"
            value={paginator.page_param}
            onChange={(page_param) => set({ page_param })}
          />
          <NumberField
            label="First page"
            min={0}
            max={1}
            value={paginator.base_page}
            onChange={(base_page) => set({ base_page })}
          />
          <TotalField value={paginator.total_path} onChange={(total_path) => set({ total_path })} />
        </>
      )}
      {paginator.type === 'cursor' && (
        <>
          <PathField
            label="Next cursor at"
            value={paginator.cursor_path}
            onChange={(cursor_path) => set({ cursor_path })}
          />
          <ParamField
            label="Cursor parameter"
            value={paginator.cursor_param}
            onChange={(cursor_param) => set({ cursor_param })}
          />
        </>
      )}
    </>
  )
}

function PathField(props: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <Field label={props.label}>
      <Input
        required
        pattern={JSON_PATH_PATTERN}
        maxLength={200}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
    </Field>
  )
}

function ParamField(props: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <Field label={props.label}>
      <Input
        required
        maxLength={100}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
    </Field>
  )
}

function NumberField(props: {
  label: string
  min: number
  max: number
  value: number
  onChange: (value: number) => void
}) {
  return (
    <Field label={props.label}>
      <Input
        required
        type="number"
        min={props.min}
        max={props.max}
        value={props.value}
        onChange={(event) => props.onChange(Number(event.target.value))}
      />
    </Field>
  )
}

function TotalField(props: {
  value: string | null | undefined
  onChange: (value: string | null) => void
}) {
  return (
    <Field
      label="Total at"
      optional
      hint="Where the answer says how many there are. Empty: stop at the first empty page."
    >
      <Input
        pattern={JSON_PATH_PATTERN}
        maxLength={200}
        placeholder="total"
        value={props.value ?? ''}
        onChange={(event) => props.onChange(event.target.value || null)}
      />
    </Field>
  )
}

/** Calls the API for the resource's first page and shows what came back. Saves nothing. */
function TryResource({
  project,
  connection,
  resource,
  parent,
  onSelector,
}: {
  project: string
  connection: string
  resource: RestResource
  parent: RestResource | null
  onSelector: (selector: string) => void
}) {
  const sample = useSampleItem(project, connection)
  const ready = resource.name !== '' && resource.path !== ''
  const found = sample.data?.data_selector

  return (
    <div>
      <div className="mb-2 flex items-center gap-4">
        <Button
          type="button"
          variant="quiet"
          disabled={!ready || sample.isPending}
          onClick={() => sample.mutate({ item: resource, parent })}
        >
          {sample.isPending ? 'Calling…' : 'Try'}
        </Button>
        <ErrorMessage error={sample.error} />
      </div>
      {sample.data && (
        <SampleRows
          sample={sample.data}
          onSelector={found && !resource.data_selector ? () => onSelector(found) : null}
        />
      )}
    </div>
  )
}

const SHOWN_ROWS = 5
const SHOWN_COLUMNS = 8

function SampleRows({ sample, onSelector }: { sample: Sample; onSelector: (() => void) | null }) {
  const rows = sample.rows.slice(0, SHOWN_ROWS)
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))].slice(0, SHOWN_COLUMNS)

  return (
    <div className="max-h-[60vh] overflow-auto rounded-md border border-border">
      <p className="mt-0 px-3 pt-2 text-muted">
        <code className="wrap-anywhere">{sample.url}</code>: {sample.row_count} rows on the first page
        {sample.data_selector && (
          <>
            , at <code>{sample.data_selector}</code>
            {onSelector && (
              <>
                {' '}
                <Button type="button" variant="link" onClick={onSelector}>
                  Use as data selector
                </Button>
              </>
            )}
          </>
        )}
        .
      </p>
      {rows.length > 0 && (
        <table className="m-0 rounded-none border-none">
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column} className="sticky top-0 whitespace-nowrap bg-surface">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                {columns.map((column) => (
                  <td key={column} className="wrap-anywhere tabular-nums">
                    {shown(row[column])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

function shown(value: unknown): string {
  if (value === undefined) {
    return ''
  }
  const text = typeof value === 'string' ? value : JSON.stringify(value)
  return text.length > 80 ? `${text.slice(0, 79)}…` : text
}
