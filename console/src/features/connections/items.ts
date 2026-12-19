import type { Capability, SourceObject } from '@/api/client'
import { initial, type JsonSchema, type Values } from '@/lib/jsonSchema'

/**
 * One item of a source: a table or resource, copied into the table of its `name`. Connectors
 * that copy tables also give it a `mode`, a `primary_key` and, to read incrementally, a
 * `cursor`.
 */
export type Item = Values & {
  name: string
  mode?: string
  primary_key?: string[]
  cursor?: unknown
}

/** Column names that usually grow when a row changes, to suggest as the cursor. */
const CURSOR_NAMES = ['updated_at', 'modified_at', 'last_modified', 'updated', 'changed_at']

/** How to copy a listed object, at first: merged when it can be, else copied whole. */
export function suggestItem(
  object: SourceObject,
  item: JsonSchema,
  capabilities: Capability[],
): Item {
  const properties = item.properties ?? {}
  const suggested = { ...(initial(item) as Values), name: object.name } as Item
  if ('primary_key' in properties) {
    suggested.primary_key = [...object.primary_key]
  }
  const cursor =
    capabilities.includes('incremental') && 'cursor' in properties
      ? object.columns.find((column) => CURSOR_NAMES.includes(column.name))?.name
      : undefined
  if ('mode' in properties) {
    const merge = capabilities.includes('merge') && object.primary_key.length > 0 && cursor
    suggested.mode = merge ? 'merge' : 'replace'
    if (merge) {
      suggested.cursor = cursor
    }
  }
  return suggested
}

/** Why the runner would refuse these items, or null: the checks every source gets. The API
 * checks these and the connector's own. */
export function itemsProblem(items: Item[], noun = 'table'): string | null {
  if (items.length === 0) {
    return `pick at least one ${noun}`
  }
  for (const item of items) {
    if (!item.name) {
      return `give each ${noun} a name`
    }
    if (items.filter((other) => other.name === item.name).length > 1) {
      return `${item.name} is listed twice`
    }
    if (item.mode === 'merge' && (item.primary_key ?? []).length === 0) {
      return `${item.name}: merge needs a primary key`
    }
  }
  return null
}
