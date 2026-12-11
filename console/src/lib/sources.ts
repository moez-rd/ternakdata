import type { Connector } from '@/api/client'
import { overrideOf } from '@/connectors'
import { itemsProblem, type Item } from '@/lib/items'
import { initial, type JsonSchema, type Values } from '@/lib/jsonSchema'

/** A new ingestion's source for a connector: its override's, or the schema's defaults. */
export function newSource(connector: Connector): Values {
  const make = overrideOf(connector.kind).newSource
  return make ? make() : (initial(connector.source_schema as JsonSchema) as Values)
}

/** Why the source cannot be saved yet, or null. The API checks this and more. */
export function sourceProblem(connector: Connector, source: Values): string | null {
  const check = overrideOf(connector.kind).sourceProblem
  if (check) {
    return check(source)
  }
  return itemsProblem((source[connector.source_items] ?? []) as Item[])
}
