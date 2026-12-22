import type { ComponentType, ReactNode } from 'react'
import type { Connector, SourceConnector } from '@/api/client'
import type { Item } from '@/features/connections/items'
import type { Values } from '@/lib/jsonSchema'

export interface SettingsFieldsProps {
  connector: Connector
  settings: Values
  onChange: (settings: Values) => void
  // The secret typed in: empty for none, or to keep the saved one.
  secret: string
  onSecretChange: (secret: string) => void
  // The saved settings when editing a connection; null when creating one.
  saved: Values | null
}

export interface SourceFieldsProps {
  connector: SourceConnector
  project: string
  connection: string
  // Without its kind, which is its connection's.
  source: Values
  onChange: (source: Values) => void
}

/** A column of the table of an ingestion's items. */
export interface ItemColumn {
  title: string
  cell: (item: Item) => ReactNode
}

/**
 * What a connector's forms do in place of the ones built from its JSON Schemas. Every part is
 * optional: a plain connector needs none.
 */
export interface ConnectorOverride {
  /** The settings and the secret field, when the generated fields are not enough. */
  SettingsFields?: ComponentType<SettingsFieldsProps>
  /** A connection's settings, as the `dt` and `dd` pairs of a Details list. */
  SettingsDetails?: ComponentType<{ settings: Values }>
  /** What an ingestion reads. */
  SourceFields?: ComponentType<SourceFieldsProps>
  /** The columns of a source's items, after the name. Default: from the JSON Schema. */
  itemColumns?: ItemColumn[]
  /** A new ingestion's source. Default: from the source's JSON Schema. */
  newSource?: () => Values
  /** Why the source cannot be saved yet, or null. Default: the checks every source gets. */
  sourceProblem?: (source: Values) => string | null
}
