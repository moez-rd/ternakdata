import type { CodeSource, TransformationKind } from '@/api/client'
import { SchemaDetails, SchemaForm } from '@/components/SchemaForm'
import { SecretField } from '@/components/SecretField'
import type { JsonSchema, Values } from '@/lib/jsonSchema'

/**
 * Where a transformation's code is: its code source's settings, from its JSON Schema, and
 * its secret, if it takes one. `savedSecret`: a secret is saved and would be kept.
 */
export function CodeFields({
  source,
  code,
  onChange,
  secret,
  onSecretChange,
  savedSecret,
}: {
  source: CodeSource
  code: Values
  onChange: (code: Values) => void
  secret: string
  onSecretChange: (secret: string) => void
  savedSecret: boolean
}) {
  return (
    <>
      <SchemaForm
        schema={source.settings_schema as JsonSchema}
        value={code}
        onChange={onChange}
        omit={['kind']}
      />
      {source.secret && (
        <SecretField
          label={savedSecret ? `New ${source.secret.label.toLowerCase()}` : source.secret.label}
          required={false}
          value={secret}
          onChange={onSecretChange}
          hint={
            savedSecret
              ? 'Leave empty to keep the saved one.'
              : `${source.secret.description}. Stored encrypted.`
          }
        />
      )}
    </>
  )
}

/** The settings of a transformation's kind, from its JSON Schema. */
export function KindFields({
  kind,
  settings,
  onChange,
}: {
  kind: TransformationKind
  settings: Values
  onChange: (settings: Values) => void
}) {
  return <SchemaForm schema={kind.settings_schema as JsonSchema} value={settings} onChange={onChange} />
}

/** A transformation's code and settings, as the `dt` and `dd` pairs of a Details list. */
export function TransformationDetails({
  source,
  kind,
  code,
  settings,
}: {
  source: CodeSource
  kind: TransformationKind
  code: Values
  settings: Values
}) {
  return (
    <>
      <SchemaDetails schema={source.settings_schema as JsonSchema} value={code} omit={['kind']} />
      <SchemaDetails schema={kind.settings_schema as JsonSchema} value={settings} />
    </>
  )
}
