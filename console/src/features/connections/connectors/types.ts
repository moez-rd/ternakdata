import type { ComponentType } from 'react'
import type { Connector, SourceConnector } from '@/api/client'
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
  projectSlug: string
  connection: string
  // Without its kind, which is its connection's.
  source: Values
  onChange: (source: Values) => void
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
  /** A source's items, as a table; `into` is catalog.namespace. */
  ItemsTable?: ComponentType<{ source: Values; into: string }>
  /** A new ingestion's source. Default: from the source's JSON Schema. */
  newSource?: () => Values
  /** Why the source cannot be saved yet, or null. Default: the checks every source gets. */
  sourceProblem?: (source: Values) => string | null
}
