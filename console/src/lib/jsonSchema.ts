/**
 * The parts of JSON Schema that connector models produce (Pydantic's output), and helpers to
 * build forms and values from them.
 */
export interface JsonSchema {
  type?: string
  title?: string
  description?: string
  default?: unknown
  enum?: unknown[]
  const?: unknown
  properties?: Record<string, JsonSchema>
  required?: string[]
  items?: JsonSchema
  additionalProperties?: boolean | JsonSchema
  anyOf?: JsonSchema[]
  oneOf?: JsonSchema[]
  $ref?: string
  $defs?: Record<string, JsonSchema>
  pattern?: string
  minLength?: number
  maxLength?: number
  minimum?: number
  maximum?: number
}

/** An object as a form edits it: a connection's settings, a source, one of its items. */
export type Values = Record<string, unknown>

/** `schema`, with a `$ref` to one of the root's `$defs` followed. */
export function resolve(schema: JsonSchema, root: JsonSchema): JsonSchema {
  if (schema.$ref === undefined) {
    return schema
  }
  const name = schema.$ref.replace('#/$defs/', '')
  const target = root.$defs?.[name]
  if (!target) {
    throw new Error(`No definition ${schema.$ref} in the schema`)
  }
  // The field's own title and description win over the definition's.
  return {
    ...target,
    title: schema.title ?? target.title,
    description: schema.description ?? target.description,
  }
}

/** What a `X | None` field takes when it is not null, and whether it may be null. */
export function unwrapNullable(
  schema: JsonSchema,
  root: JsonSchema,
): { schema: JsonSchema; nullable: boolean } {
  const variants = schema.anyOf
  if (variants?.length === 2 && variants.some((variant) => variant.type === 'null')) {
    const inner = variants.find((variant) => variant.type !== 'null') as JsonSchema
    // The field's own title, description and default, without the union.
    const outer = { ...schema }
    delete outer.anyOf
    return { schema: { ...resolve(inner, root), ...outer }, nullable: true }
  }
  return { schema: resolve(schema, root), nullable: false }
}

/** The schema of an object's items field: a list of objects. */
export function itemSchema(schema: JsonSchema, field: string): JsonSchema {
  const items = schema.properties?.[field]?.items
  if (!items) {
    throw new Error(`The source has no list ${field}`)
  }
  return { ...resolve(items, schema), $defs: schema.$defs }
}

/** A new value of `schema`, from its defaults: what a form starts with. */
export function initial(schema: JsonSchema, root: JsonSchema = schema): unknown {
  if (schema.default !== undefined) {
    return structuredClone(schema.default)
  }
  const { schema: resolved, nullable } = unwrapNullable(schema, root)
  if (nullable) {
    return null
  }
  if (resolved.const !== undefined) {
    return resolved.const
  }
  // A choice of shapes with no default here (pydantic's default_factory, as a REST API
  // connection's auth): the first shape, which the model puts first as its default.
  const choices = resolved.oneOf ?? resolved.anyOf
  if (choices?.length) {
    return initial(choices[0], root)
  }
  if (resolved.enum) {
    return resolved.enum[0]
  }
  switch (resolved.type) {
    case 'object':
      return Object.fromEntries(
        Object.entries(resolved.properties ?? {}).map(([name, property]) => [
          name,
          initial(property, root),
        ]),
      )
    case 'array':
      return []
    case 'string':
      return ''
    case 'boolean':
      return false
    default:
      return null
  }
}

/** A property's label: its title, else its name. */
export function titleOf(name: string, schema: JsonSchema): string {
  return schema.title ?? name
}

/** A value as one line of text, for details and tables. */
export function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  if (Array.isArray(value)) {
    return value.length > 0 ? value.map(formatValue).join(', ') : '—'
  }
  if (typeof value === 'object') {
    const keys = Object.keys(value)
    return keys.length > 0 ? keys.join(', ') : '—'
  }
  return String(value)
}

/** An object's values as labels and texts, from its JSON Schema, without those it leaves empty. */
export function schemaPairs(
  schema: JsonSchema,
  value: Values,
  omit: string[] = [],
): { label: string; text: string }[] {
  return Object.entries(resolve(schema, schema).properties ?? {})
    .filter(([name]) => !omit.includes(name) && formatValue(value[name]) !== '—')
    .map(([name, property]) => ({
      label: titleOf(name, unwrapNullable(property, schema).schema),
      text: formatValue(value[name]),
    }))
}
