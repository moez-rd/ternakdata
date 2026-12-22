import { can } from '@/features/connections/api'
import { FilesTry } from '@/features/ingestions/FilesTry'
import { ObjectPicker } from '@/features/connections/ObjectPicker'
import { SchemaForm } from '@/components/SchemaForm'
import { overrideOf } from '@/features/connections/connectors'
import type { SourceFieldsProps } from '@/features/connections/connectors/types'
import type { JsonSchema } from '@/lib/jsonSchema'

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
  return (
    <>
      <SchemaForm
        schema={schema}
        value={source}
        onChange={onChange}
        omit={[connector.source_items, connector.source_scope ?? '']}
      />
      <ObjectPicker {...props} />
    </>
  )
}
