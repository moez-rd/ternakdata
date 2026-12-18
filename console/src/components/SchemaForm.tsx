import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Checkbox } from '@/components/ui/Checkbox'
import { KeyValueFields } from '@/components/KeyValueFields'
import { Banner } from '@/components/ui/Banner'
import { Select } from '@/components/ui/Select'
import {
  formatValue,
  initial,
  resolve,
  titleOf,
  unwrapNullable,
  type JsonSchema,
  type Values,
} from '@/lib/jsonSchema'

/**
 * Fields for an object, rendered from its JSON Schema: one per property, in order, labelled
 * with its title and described with its description. `omit` leaves properties out, for a
 * caller that renders them itself. A kind whose models need more has an override, such as a
 * connector's in src/features/connections/connectors/.
 */
export function SchemaForm({
  schema,
  root = schema,
  value,
  onChange,
  omit = [],
}: {
  schema: JsonSchema
  root?: JsonSchema
  value: Values
  onChange: (value: Values) => void
  omit?: string[]
}) {
  const resolved = resolve(schema, root)
  const required = resolved.required ?? []

  return (
    <>
      {Object.entries(resolved.properties ?? {})
        .filter(([name]) => !omit.includes(name))
        .map(([name, property]) => (
          <SchemaField
            key={name}
            name={name}
            schema={property}
            root={root}
            required={required.includes(name)}
            value={value[name]}
            onChange={(next) => onChange({ ...value, [name]: next })}
          />
        ))}
    </>
  )
}

/** An object's values as the `dt` and `dd` pairs of a Details list, from its JSON Schema. */
export function SchemaDetails({
  schema,
  root = schema,
  value,
  omit = [],
}: {
  schema: JsonSchema
  root?: JsonSchema
  value: Values
  omit?: string[]
}) {
  const resolved = resolve(schema, root)

  return (
    <>
      {Object.entries(resolved.properties ?? {})
        .filter(([name]) => !omit.includes(name))
        .map(([name, property]) => (
          <Pair key={name} label={titleOf(name, unwrapNullable(property, root).schema)}>
            {formatValue(value[name]) === '—' ? '—' : <code>{formatValue(value[name])}</code>}
          </Pair>
        ))}
    </>
  )
}

function Pair({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  )
}

function SchemaField({
  name,
  schema,
  root,
  required,
  value,
  onChange,
}: {
  name: string
  schema: JsonSchema
  root: JsonSchema
  required: boolean
  value: unknown
  onChange: (value: unknown) => void
}) {
  const { schema: field, nullable } = unwrapNullable(schema, root)
  const label = titleOf(name, field)
  const hint = field.description && <small className="text-muted">{sentence(field.description)}</small>
  const items = field.items && resolve(field.items, root)
  const values = field.additionalProperties
  const mapOfText = typeof values === 'object' && values.type === 'string'

  if (field.enum) {
    const options = field.enum.map((option) => ({ value: String(option), label: String(option) }))
    return (
      <label>
        {label}
        <Select
          value={value === null || value === undefined ? '' : String(value)}
          onValueChange={(next) => onChange(next === '' ? null : next)}
          options={nullable ? [{ value: '', label: 'none' }, ...options] : options}
        />
        {hint}
      </label>
    )
  }
  if (field.type === 'boolean') {
    return (
      <>
        <Checkbox checked={value === true} onCheckedChange={onChange}>
          {label}
        </Checkbox>
        {hint}
      </>
    )
  }
  if (field.type === 'integer' || field.type === 'number') {
    return (
      <label>
        {label}
        <input
          required={required && !nullable}
          type="number"
          step={field.type === 'integer' ? 1 : 'any'}
          min={field.minimum}
          max={field.maximum}
          value={typeof value === 'number' ? value : ''}
          onChange={(event) =>
            onChange(event.target.value === '' ? null : Number(event.target.value))
          }
        />
        {hint}
      </label>
    )
  }
  if (field.type === 'string') {
    return (
      <label>
        {label}
        <input
          required={required && !nullable}
          pattern={htmlPattern(field.pattern)}
          minLength={field.minLength}
          maxLength={field.maxLength}
          autoComplete="off"
          value={typeof value === 'string' ? value : ''}
          onChange={(event) =>
            onChange(event.target.value === '' && nullable ? null : event.target.value)
          }
        />
        {hint}
      </label>
    )
  }
  if (field.type === 'array' && items?.type === 'string') {
    return (
      <ListField
        label={label}
        hint={hint}
        item={items}
        value={Array.isArray(value) ? (value as string[]) : []}
        onChange={onChange}
      />
    )
  }
  if (field.type === 'array' && items?.type === 'object') {
    return (
      <fieldset>
        <legend>{label}</legend>
        {hint}
        <ObjectList
          item={items}
          root={root}
          value={Array.isArray(value) ? (value as Values[]) : []}
          onChange={onChange}
        />
      </fieldset>
    )
  }
  if (field.type === 'object' && mapOfText) {
    return (
      <KeyValueFields
        legend={label}
        value={(value ?? {}) as Record<string, string>}
        onChange={onChange}
        hint={field.description && sentence(field.description)}
      />
    )
  }
  if (field.type === 'object' && field.properties) {
    return (
      <fieldset>
        <legend>{label}</legend>
        {hint}
        <SchemaForm
          schema={field}
          root={root}
          value={(value ?? initial(field, root)) as Values}
          onChange={onChange}
        />
      </fieldset>
    )
  }
  return (
    <Banner tone="info">
      {label}: the console cannot edit this field. Its kind needs a form of its own, such as
      a connector's in src/features/connections/connectors/.
    </Banner>
  )
}

/** A list of names, typed with commas between them. */
function ListField({
  label,
  hint,
  item,
  value,
  onChange,
}: {
  label: string
  hint: ReactNode
  item: JsonSchema
  value: string[]
  onChange: (value: string[]) => void
}) {
  // What was typed, so a trailing comma or space is not lost.
  const [text, setText] = useState(value.join(', '))
  const one = htmlPattern(item.pattern)?.replace(/^\^|\$$/g, '')

  return (
    <label>
      {label}
      <input
        pattern={one && `${one}(\\s*,\\s*${one})*`}
        value={text}
        onChange={(event) => {
          setText(event.target.value)
          onChange(
            event.target.value
              .split(',')
              .map((part) => part.trim())
              .filter((part) => part !== ''),
          )
        }}
      />
      {hint ?? <small className="text-muted">By commas.</small>}
    </label>
  )
}

/** A list of objects, one card each, added and removed. */
function ObjectList({
  item,
  root,
  value,
  onChange,
}: {
  item: JsonSchema
  root: JsonSchema
  value: Values[]
  onChange: (value: Values[]) => void
}) {
  // Keys that follow the cards when one is removed, as their names may be blank or repeated.
  const [keys, setKeys] = useState(() => value.map(() => crypto.randomUUID()))

  return (
    <>
      {value.map((entry, index) => (
        <Card as="fieldset" key={keys[index]}>
          <legend>{typeof entry.name === 'string' && entry.name ? entry.name : 'New'}</legend>
          <SchemaForm
            schema={item}
            root={root}
            value={entry}
            onChange={(changed) => onChange(value.map((e, i) => (i === index ? changed : e)))}
          />
          <Button
            type="button"
            variant="quiet"
            onClick={() => {
              setKeys(keys.filter((_, i) => i !== index))
              onChange(value.filter((_, i) => i !== index))
            }}
          >
            Remove
          </Button>
        </Card>
      ))}
      <Button
        type="button"
        variant="quiet"
        onClick={() => {
          setKeys([...keys, crypto.randomUUID()])
          onChange([...value, initial(item, root) as Values])
        }}
      >
        Add
      </Button>
    </>
  )
}

/** A schema's pattern as an input's pattern takes it, or undefined if the browser would not. */
function htmlPattern(pattern: string | undefined): string | undefined {
  if (pattern === undefined) {
    return undefined
  }
  try {
    new RegExp(pattern, 'v')
    return pattern
  } catch {
    return undefined
  }
}

/** A description as a sentence: with a full stop. */
function sentence(text: string): string {
  return /[.!?]$/.test(text) ? text : `${text}.`
}
