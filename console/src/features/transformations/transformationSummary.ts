import type { PythonParameter } from '@/api/client'
import type { SummaryPart } from '@/components/templates/FormReview'
import { runAsText } from '@/features/service-accounts/accountName'
import { derivedSettings } from '@/features/transformations/kinds'
import { parameterText } from '@/features/transformations/transformationForm'
import type { TransformationForm } from '@/features/transformations/useTransformationForm'
import { mainFilePath } from '@/features/versions/publishedTarget'
import { schemaPairs, type JsonSchema } from '@/lib/jsonSchema'

/** What was chosen in each step. */
export function summaryOf(form: TransformationForm): SummaryPart[] {
  const { values, kind, source, request } = form
  const { code } = values
  const settings = request.settings ?? {}
  const parameters = (settings.parameters ?? []) as PythonParameter[]
  const catalog = form.catalogs.find((c) => c.sql_name === values.catalog)
  const schema = kind.settings_schema as JsonSchema
  const set = [
    ...schemaPairs(schema, settings, ['reads', 'writes', 'parameters', ...derivedSettings(kind.kind, code)]),
    ...(parameters.length > 0
      ? [{ label: 'Parameters', text: parameters.map(parameterText).join(', ') }]
      : []),
  ]
  return [
    {
      title: 'Code',
      pairs: [
        { label: 'Kind', text: kind.title },
        { label: 'From', text: source.title },
        ...(code.kind === 'workspace'
          ? [
              { label: 'Workspace', text: form.workspace?.display_name ?? '' },
              { label: 'Main file', text: mainFilePath(String(code.folder ?? ''), String(code.main)) },
            ]
          : schemaPairs(source.settings_schema as JsonSchema, code, ['kind'])),
        ...(source.secret && values.secret ? [{ label: source.secret.label, text: 'Entered' }] : []),
      ],
    },
    { title: 'Settings', pairs: set.length > 0 ? set : [{ label: 'Settings', text: 'None' }] },
    {
      title: 'Destination',
      pairs: [
        { label: 'Catalog', text: catalog?.display_name ?? values.catalog },
        { label: 'Default namespace', text: values.namespace },
        { label: 'Runs as', text: form.runAs ? runAsText(form.runAs) : '' },
        ...schemaPairs(schema, { reads: settings.reads, writes: settings.writes }),
      ],
    },
  ]
}
