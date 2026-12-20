import type { SourceConnector } from '@/api/client'
import { can } from '@/features/connections/api'
import { FilesTry } from '@/features/ingestions/FilesTry'
import { ObjectPicker } from '@/features/connections/ObjectPicker'
import { SchemaDetails, SchemaForm } from '@/components/SchemaForm'
import { overrideOf } from '@/features/connections/connectors'
import type { SourceFieldsProps } from '@/features/connections/connectors/types'
import type { Item } from '@/features/connections/items'
import {
  formatValue,
  itemSchema,
  titleOf,
  unwrapNullable,
  type JsonSchema,
  type Values,
} from '@/lib/jsonSchema'
import { MODE_LABELS } from '@/features/connections/modes'

/**
 * What an ingestion reads: its connector's override, or generated. With the list_objects
 * capability, its items are picked from the tables the connection lists. A connector that
 * reads files gets the generated form, and Try for each set of files with sample.
 */
export function SourceFields(props: SourceFieldsProps) {
  const Override = overrideOf(props.connector.kind).SourceFields
  if (Override) {
    return <Override {...props} />
  }
  const { connector, source, onChange } = props
  const schema = connector.source_schema as JsonSchema
  if (connector.reads === 'files') {
    return (
      <>
        <SchemaForm schema={schema} value={source} onChange={onChange} />
        {can(connector, 'sample') && <FilesTry {...props} />}
      </>
    )
  }
  if (!can(connector, 'list_objects')) {
    return <SchemaForm schema={schema} value={source} onChange={onChange} />
  }
  const items = schema.properties?.[connector.source_items] ?? {}

  return (
    <>
      <SchemaForm
        schema={schema}
        value={source}
        onChange={onChange}
        omit={[connector.source_items, connector.source_scope ?? '']}
      />
      <fieldset>
        <legend>{titleOf(connector.source_items, items)}</legend>
        <ObjectPicker {...props} />
      </fieldset>
    </>
  )
}

/** A source's own settings, such as its schema, as `dt` and `dd` pairs of a Details list. */
export function SourceDetails({ connector, source }: { connector: SourceConnector; source: Values }) {
  return (
    <SchemaDetails
      schema={connector.source_schema as JsonSchema}
      value={source}
      omit={[connector.source_items, 'kind']}
    />
  )
}

/** A source's items, one row each, landing in `into`: tables of catalog.namespace, or for
 * files, folders below a volume folder's logical path (ending in "/"). */
export function ItemsTable({
  connector,
  source,
  into,
}: {
  connector: SourceConnector
  source: Values
  into: string
}) {
  const Override = overrideOf(connector.kind).ItemsTable
  if (Override) {
    return <Override source={source} into={into} />
  }
  const item = itemSchema(connector.source_schema as JsonSchema, connector.source_items)
  const columns = Object.entries(item.properties ?? {}).filter(([name]) => name !== 'name')
  const items = (source[connector.source_items] ?? []) as Item[]

  return (
    <div className="overflow-x-auto">
      <table>
        <thead>
          <tr>
            <th>{connector.reads === 'files' ? 'Folder' : 'Table'}</th>
            {columns.map(([name, property]) => (
              <th key={name}>{titleOf(name, unwrapNullable(property, item).schema)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.name}>
              <td>
                <code className="wrap-anywhere">
                  {connector.reads === 'files' ? `${into}${it.name}/` : `${into}.${it.name}`}
                </code>
              </td>
              {columns.map(([name]) => (
                <td key={name}>
                  {name === 'mode' ? (MODE_LABELS[String(it.mode)] ?? it.mode) : formatValue(it[name])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
