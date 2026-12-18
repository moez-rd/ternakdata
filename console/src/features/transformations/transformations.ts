import type { CodeSource, TransformationKind } from '@/api/client'
import { initial, type JsonSchema, type Values } from '@/lib/jsonSchema'

/** New code settings of `source`, from its schema's defaults. */
export function newCode(source: CodeSource): Values {
  return { ...(initial(source.settings_schema as JsonSchema) as Values), kind: source.kind }
}

/** New settings of `kind`, from its schema's defaults. */
export function newSettings(kind: TransformationKind): Values {
  return initial(kind.settings_schema as JsonSchema) as Values
}
