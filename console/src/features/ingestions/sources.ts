import type { SourceConnector } from '@/api/client'
import { overrideOf } from '@/features/connections/connectors'
import { itemsProblem, type Item } from '@/features/connections/items'
import { initial, type JsonSchema, type Values } from '@/lib/jsonSchema'

/** A new ingestion's source for a connector: its override's, or the schema's defaults. */
export function newSource(connector: SourceConnector): Values {
  const make = overrideOf(connector.kind).newSource
  return make ? make() : (initial(connector.source_schema as JsonSchema) as Values)
}

/** Why the source cannot be saved yet, or null. The API checks this and more. */
export function sourceProblem(connector: SourceConnector, source: Values): string | null {
  const check = overrideOf(connector.kind).sourceProblem
  if (check) {
    return check(source)
  }
  const noun = connector.reads === 'files' ? 'set of files' : 'table'
  return itemsProblem((source[connector.source_items] ?? []) as Item[], noun)
}
