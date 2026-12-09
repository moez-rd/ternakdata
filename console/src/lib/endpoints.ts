import type { EndpointParameter, ParameterType } from '../api/client'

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

/** A shell command that calls the endpoint with a bearer token, for the docs of a call. */
export function curlCommand(url: string): string {
  return `curl -H "Authorization: Bearer $TOKEN" '${url}'`
}
