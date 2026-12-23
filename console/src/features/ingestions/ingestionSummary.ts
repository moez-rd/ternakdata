import type { SummaryPart } from '@/components/templates/FormReview'
import { itemsByMode } from '@/features/ingestions/ingestionForm'
import { pythonMainPath } from '@/features/ingestions/pythonSource'
import type { IngestionForm } from '@/features/ingestions/useIngestionForm'
import { runAsText } from '@/features/service-accounts/accountName'
import { schemaPairs, type JsonSchema } from '@/lib/jsonSchema'

type Pairs = SummaryPart['pairs']

/** What was chosen in each step. */
export function summaryOf(form: IngestionForm): SummaryPart[] {
  const { values, connector, connection, connectors } = form
  const read: Pairs = connection
    ? [
        { label: 'Connection', text: connection.display_name },
        {
          label: 'Type',
          text: connectors.find((k) => k.kind === connection.kind)?.title ?? connection.kind,
        },
      ]
    : []
  const source: Pairs =
    values.from === 'volume'
      ? [{ label: 'Volume', text: values.sourceVolume }]
      : values.from === 'python'
        ? [{ label: 'Reads from', text: 'Python code' }, ...read]
        : read
  const data: Pairs = connector
    ? [
        ...schemaPairs(connector.source_schema as JsonSchema, values.source, [
          connector.source_items,
        ]),
        ...itemsByMode(form.items).map(({ label, names }) => ({ label, text: names.join(', ') })),
      ]
    : [
        { label: 'Workspace', text: form.workspace?.display_name ?? '' },
        { label: 'Main file', text: pythonMainPath(values.python) },
        { label: 'Function', text: values.python.function },
      ]
  const catalog = form.catalogs.find((c) => c.sql_name === values.catalog)
  const destination: Pairs = [
    { label: 'Catalog', text: catalog?.display_name ?? values.catalog },
    ...(form.files
      ? [
          { label: 'Volume', text: values.volume },
          { label: 'Folder', text: values.folder || 'None' },
        ]
      : [{ label: 'Namespace', text: values.namespace }]),
    { label: 'Runs as', text: form.runAs ? runAsText(form.runAs) : '' },
    ...form.offer.summary,
  ]
  return [
    { title: 'Source', pairs: source },
    { title: connector ? 'Data' : 'Code', pairs: data },
    { title: 'Destination', pairs: destination },
  ]
}
