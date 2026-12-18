import type { Connector } from '@/api/client'
import { SchemaDetails, SchemaForm } from '@/components/SchemaForm'
import { SecretField } from '@/components/SecretField'
import { overrideOf } from '@/features/connections/connectors'
import type { SettingsFieldsProps } from '@/features/connections/connectors/types'
import type { JsonSchema, Values } from '@/lib/jsonSchema'

/** A connection's settings and secret fields: its connector's override, or generated. */
export function ConnectionFields(props: SettingsFieldsProps) {
  const Override = overrideOf(props.connector.kind).SettingsFields
  if (Override) {
    return <Override {...props} />
  }
  const { connector, settings, onChange, secret, onSecretChange, saved } = props

  return (
    <>
      <SchemaForm
        schema={connector.settings_schema as JsonSchema}
        value={settings}
        onChange={onChange}
      />
      <SecretField
        label={saved ? `New ${connector.secret.label.toLowerCase()}` : connector.secret.label}
        required={saved === null && connector.secret.always}
        value={secret}
        onChange={onSecretChange}
        hint={
          saved
            ? 'Leave empty to keep the saved one.'
            : `Stored encrypted. It is never shown again; you can replace it later.${
                connector.secret.always ? '' : ' Leave empty if these settings need none.'
              }`
        }
      />
    </>
  )
}

/** A connection's settings, as the `dt` and `dd` pairs of a Details list. */
export function ConnectionDetails({
  connector,
  settings,
}: {
  connector: Connector
  settings: Values
}) {
  const Override = overrideOf(connector.kind).SettingsDetails

  return (
    <>
      <dt>Kind</dt>
      <dd>{connector.title}</dd>
      {Override ? (
        <Override settings={settings} />
      ) : (
        <SchemaDetails schema={connector.settings_schema as JsonSchema} value={settings} />
      )}
    </>
  )
}
