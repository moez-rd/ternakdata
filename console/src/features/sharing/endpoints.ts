import type {
  EndpointParameter,
  EndpointResult,
  ParameterType,
  QueryResult,
  SharedCollection,
} from '@/api/client'

export const PARAMETER_TYPES: { value: ParameterType; label: string }[] = [
  { value: 'string', label: 'Text' },
  { value: 'integer', label: 'Whole number' },
  { value: 'number', label: 'Number' },
  { value: 'boolean', label: 'True or false' },
  { value: 'date', label: 'Date' },
]

export function typeLabel(type: ParameterType): string {
  return PARAMETER_TYPES.find((option) => option.value === type)?.label ?? type
}

/** A parameter as the form edits it: an empty default means none. */
export type ParameterDraft = {
  name: string
  type: ParameterType
  default: string
  description: string
}

export function toDraft(parameter: EndpointParameter): ParameterDraft {
  return {
    name: parameter.name,
    type: parameter.type,
    default: parameter.default ?? '',
    description: parameter.description ?? '',
  }
}

export function fromDraft(draft: ParameterDraft): EndpointParameter {
  return {
    name: draft.name.trim(),
    type: draft.type,
    default: draft.default === '' ? null : draft.default,
    description: draft.description.trim(),
  }
}

/**
 * The named parameters (:name) a query seems to use, in order, to start the list from.
 * A rough reading: it skips quoted text and Spark's :: casts, but the control plane has
 * the last word when the endpoint is saved.
 */
export function parametersInSql(sql: string): string[] {
  const unquoted = sql.replace(/'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|`[^`]*`/g, "''")
  const names = [...unquoted.matchAll(/(?<![:\w]):([a-z_][a-z0-9_]*)/g)].map((m) => m[1])
  return [...new Set(names)]
}

/** An endpoint's result with each row as a list of values, in the order of its columns. */
export function tableOf({ columns, rows, truncated }: EndpointResult): QueryResult {
  return { columns, rows: rows.map((row) => columns.map(({ name }) => row[name])), truncated }
}

/** The names of the collections that hold an endpoint, in a sentence: "Finance and Partners". */
export function collectionNames(collections: { display_name: string }[]): string {
  return new Intl.ListFormat('en').format(collections.map((c) => c.display_name))
}

/** An endpoint given to the reader, with the collections that give it. */
export interface SharedEndpoint {
  project: SharedCollection['project']
  endpoint: SharedCollection['endpoints'][number]
  collections: SharedCollection[]
  /** One of them enables HTTP, which is enough to call it. */
  callable: boolean
}

/** What is given to the reader, each endpoint once, however many collections hold it. */
export function sharedEndpoints(collections: SharedCollection[]): SharedEndpoint[] {
  const found = new Map<string, SharedEndpoint>()
  for (const collection of collections) {
    const callable = collection.protocols.includes('http')
    for (const endpoint of collection.endpoints) {
      const known = found.get(endpoint.id)
      if (known) {
        known.collections.push(collection)
        known.callable ||= callable
      } else {
        found.set(endpoint.id, {
          project: collection.project,
          endpoint,
          collections: [collection],
          callable,
        })
      }
    }
  }
  return [...found.values()]
}

/** A shell command that calls the endpoint with a bearer token, for the docs of a call. */
export function curlCommand(url: string): string {
  return `curl -H "Authorization: Bearer $TOKEN" '${url}'`
}
