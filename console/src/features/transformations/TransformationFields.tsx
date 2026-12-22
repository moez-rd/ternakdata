import { useQuery } from '@tanstack/react-query'
import type { CodeSource, PythonParameter, TransformationKind } from '@/api/client'
import { SchemaDetails, SchemaForm } from '@/components/SchemaForm'
import { SecretField } from '@/components/SecretField'
import { Field, Fieldset } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import { catalogsQuery } from '@/features/catalogs/api'
import { acceptsMain, mainHint, mainSetting, usesPythonSettings } from '@/features/transformations/kinds'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import type { JsonSchema, Values } from '@/lib/jsonSchema'

/**
 * Where a transformation's code is: its code source's settings, from its JSON Schema, and
 * its secret, if it takes one. A workspace folder's main file is picked on a tree, as its
 * kind can run it. `savedSecret`: a secret is saved and would be kept.
 */
export function CodeFields({
  project,
  kind,
  source,
  code,
  onChange,
  secret,
  onSecretChange,
  savedSecret,
}: {
  project: string
  kind: string
  source: CodeSource
  code: Values
  onChange: (code: Values) => void
  secret: string
  onSecretChange: (secret: string) => void
  savedSecret: boolean
}) {
  const workspace = source.kind === 'workspace'
  return (
    <>
      <SchemaForm
        schema={source.settings_schema as JsonSchema}
        value={code}
        onChange={onChange}
        omit={workspace ? ['kind', 'main'] : ['kind']}
      />
      {workspace && (
        <MainFilePicker
          project={project}
          accepts={(path) => acceptsMain(kind, path)}
          hint={mainHint(kind)}
          folder={typeof code.folder === 'string' ? code.folder : ''}
          value={typeof code.main === 'string' ? code.main : ''}
          onChange={(main) => onChange({ ...code, main })}
        />
      )}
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

/**
 * The settings of a transformation's kind, from its JSON Schema. With `workspace` code, the
 * setting its main file decides is left out. A Python transformation picks the other
 * catalogs it reads or writes from the project's.
 */
export function KindFields({
  project,
  kind,
  settings,
  onChange,
  catalog,
  workspace,
}: {
  project: string
  kind: TransformationKind
  settings: Values
  onChange: (settings: Values) => void
  /** The catalog it writes to. */
  catalog: string
  workspace: boolean
}) {
  const schema = kind.settings_schema as JsonSchema
  const derived = workspace ? [mainSetting(kind.kind) ?? ''] : []
  if (!usesPythonSettings(kind.kind)) {
    return <SchemaForm schema={schema} value={settings} onChange={onChange} omit={derived} />
  }
  return (
    <>
      <SchemaForm
        schema={schema}
        value={settings}
        onChange={onChange}
        omit={[...derived, 'reads', 'writes', 'parameters']}
      />
      <CatalogAccess project={project} catalog={catalog} settings={settings} onChange={onChange} />
      <SchemaForm
        schema={schema}
        value={settings}
        onChange={onChange}
        omit={['main', 'reads', 'writes']}
      />
    </>
  )
}

type Access = 'none' | 'read' | 'write'

/** The project's other active catalogs, each with what a Python or notebook transformation
 * does to it. */
function CatalogAccess({
  project,
  catalog,
  settings,
  onChange,
}: {
  project: string
  catalog: string
  settings: Values
  onChange: (settings: Values) => void
}) {
  const { data: catalogs } = useQuery(catalogsQuery(project))
  const others = (catalogs ?? []).filter((c) => c.status === 'active' && c.sql_name !== catalog)
  const reads = (settings.reads as string[] | undefined) ?? []
  const writes = (settings.writes as string[] | undefined) ?? []
  const accessOf = (name: string): Access =>
    writes.includes(name) ? 'write' : reads.includes(name) ? 'read' : 'none'

  function change(name: string, access: Access) {
    onChange({
      ...settings,
      reads: [...reads.filter((s) => s !== name), ...(access === 'read' ? [name] : [])],
      writes: [...writes.filter((s) => s !== name), ...(access === 'write' ? [name] : [])],
    })
  }

  return (
    <Fieldset
      legend="Other catalogs"
      hint={
        <>
          It writes <code>{catalog || 'its catalog'}</code>. Its runs get only the catalogs below
          besides: writing one it only reads fails.
        </>
      }
    >
      {others.length === 0 && (
        <p className="m-0 text-muted">The project has no other active catalog.</p>
      )}
      {others.map((other) => (
        <Field key={other.sql_name} label={`${other.display_name} (${other.sql_name})`}>
          <Select
            value={accessOf(other.sql_name)}
            onValueChange={(next) => change(other.sql_name, next as Access)}
            options={[
              { value: 'none', label: 'No access' },
              { value: 'read', label: 'Reads' },
              { value: 'write', label: 'Reads and writes' },
            ]}
          />
        </Field>
      ))}
    </Fieldset>
  )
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
  const parameters = usesPythonSettings(kind.kind) ? (settings.parameters as PythonParameter[]) : null
  return (
    <>
      <SchemaDetails schema={source.settings_schema as JsonSchema} value={code} omit={['kind']} />
      <SchemaDetails
        schema={kind.settings_schema as JsonSchema}
        value={settings}
        omit={parameters ? ['parameters'] : []}
      />
      {parameters && (
        <>
          <dt>Parameters</dt>
          <dd>
            {parameters.length === 0
              ? '—'
              : parameters.map((parameter, index) => (
                  <span key={parameter.name}>
                    {index > 0 && ', '}
                    <code>{parameter.name}</code> ({parameter.type}
                    {parameter.default != null && ` = ${parameter.default}`})
                  </span>
                ))}
          </dd>
        </>
      )}
    </>
  )
}
