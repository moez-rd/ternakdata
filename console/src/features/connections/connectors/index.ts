/**
 * Overrides of the forms the console builds from each connector's JSON Schemas, by kind.
 * Register one only when the generated forms are not enough.
 */
import { custom } from '@/features/connections/connectors/custom'
import { restApi } from '@/features/connections/connectors/rest_api'
import type { ConnectorOverride } from '@/features/connections/connectors/types'

const OVERRIDES: Record<string, ConnectorOverride> = {
  custom,
  rest_api: restApi,
}

/** The override of `kind`: empty for a connector that has none. */
export function overrideOf(kind: string): ConnectorOverride {
  return OVERRIDES[kind] ?? {}
}
