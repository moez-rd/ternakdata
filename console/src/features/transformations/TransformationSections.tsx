import { SchemaForm } from '@/components/SchemaForm'
import { SecretField } from '@/components/SecretField'
import { FormSection } from '@/components/templates/FormPage'
import { Banner } from '@/components/ui/Banner'
import { Checkbox } from '@/components/ui/Checkbox'
import { Field } from '@/components/ui/Field'
import { Properties, Property } from '@/components/ui/Properties'
import { RadioCards } from '@/components/ui/RadioCards'
import { Select } from '@/components/ui/Select'
import { NamespaceField } from '@/features/catalogs/NamespaceField'
import { RunAsField } from '@/features/service-accounts/RunAs'
import {
  acceptsMain,
  derivedSettings,
  mainHint,
  usesPythonSettings,
} from '@/features/transformations/kinds'
import type { TransformationForm } from '@/features/transformations/useTransformationForm'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import { SharedWorkspaceField } from '@/features/workspaces/SharedWorkspaceField'
import type { JsonSchema } from '@/lib/jsonSchema'

// What each kind of transformation runs.
const KIND_HINTS: Record<string, string> = {
  dbt: 'A dbt project: its models, built on a Spark of each run’s own.',
  python: 'A Python file, run with a Spark of each run’s own on the catalogs it names.',
  notebook: 'A notebook, its cells run in order. Each run keeps the executed notebook.',
}

// What each code source means for runs.
const SOURCE_HINTS: Record<string, string> = {
  git: 'A branch or tag of a Git repository: each run takes its latest commit.',
  workspace:
    'A folder of a shared workspace of the project: runs take the version published last.',
}

/** The cards with what it runs and where the code is. Once saved, the kind and the kind of
 * place stay. */
export function CodeSection({ form }: { form: TransformationForm }) {
  const { saved, kind, kinds, source, sources } = form
  if (saved) {
    return (
      <FormSection title="Code">
        <Properties columns={2}>
          <Property label="Kind">{kind.title}</Property>
          <Property label="From">{source.title}</Property>
        </Properties>
        <CodeFields form={form} />
      </FormSection>
    )
  }
  return (
    <>
      <FormSection title="Kind">
        <RadioCards
          label="Kind"
          value={kind.kind}
          onValueChange={form.changeKind}
          options={kinds.map((k) => ({ value: k.kind, title: k.title, hint: KIND_HINTS[k.kind] }))}
        />
      </FormSection>
      <FormSection title="Code">
        <RadioCards
          label="Code from"
          value={source.kind}
          onValueChange={form.changeSource}
          options={sources.map((s) => ({ value: s.kind, title: s.title, hint: SOURCE_HINTS[s.kind] }))}
        />
        <CodeFields form={form} />
      </FormSection>
    </>
  )
}

/** The code source's settings, from its JSON Schema, and its secret, if it takes one. For
 * code in a workspace, that is picked first, and its main file on a tree, as the kind can run
 * it. */
function CodeFields({ form }: { form: TransformationForm }) {
  const { values, kind, source } = form
  const { code } = values
  const workspace = source.kind === 'workspace' ? String(code.workspace_id ?? '') : null
  return (
    <>
      {workspace !== null && (
        <SharedWorkspaceField
          project={form.project}
          value={workspace}
          // Another workspace has other files.
          onChange={(workspace_id) =>
            form.change({ code: { ...code, workspace_id, folder: '', main: '' } })
          }
        />
      )}
      <SchemaForm
        // Another place starts with fields of its own.
        key={source.kind}
        schema={source.settings_schema as JsonSchema}
        value={code}
        onChange={(next) => form.change({ code: next })}
        omit={workspace !== null ? ['kind', 'workspace_id', 'main'] : ['kind']}
      />
      {workspace !== null && (
        <MainFilePicker
          key={workspace}
          project={form.project}
          workspace={workspace}
          accepts={(path) => acceptsMain(kind.kind, path)}
          hint={mainHint(kind.kind)}
          folder={typeof code.folder === 'string' ? code.folder : ''}
          value={typeof code.main === 'string' ? code.main : ''}
          onChange={(main) => form.change({ code: { ...code, main } })}
        />
      )}
      <CodeSecret form={form} />
    </>
  )
}

function CodeSecret({ form }: { form: TransformationForm }) {
  const { saved, values, source } = form
  const { secret } = source
  if (!secret) {
    return null
  }
  const name = secret.label.toLowerCase()
  const has = saved?.has_code_secret ?? false
  // As the control plane decides for Git: a token is kept for the same repository only.
  const moved = saved?.code.kind === 'git' && values.code.url !== saved.code.url
  const kept = has && !moved && !values.removeSecret
  return (
    <>
      {(moved || !values.removeSecret) && (
        <SecretField
          label={kept ? `New ${name}` : secret.label}
          required={false}
          value={values.secret}
          onChange={(next) => form.change({ secret: next })}
          hint={
            kept ? 'Leave empty to keep the saved one.' : `${secret.description}. Stored encrypted.`
          }
        />
      )}
      {has &&
        (moved ? (
          <Banner tone="warn" className="mb-0">
            The saved {name} is removed with a new repository URL: enter one for the new repository
            if it needs it.
          </Banner>
        ) : (
          <Checkbox
            checked={values.removeSecret}
            onCheckedChange={(removeSecret) => form.change({ removeSecret, secret: '' })}
          >
            Remove the saved {name}
          </Checkbox>
        ))}
    </>
  )
}

/** The card with the settings of its kind, from its JSON Schema, without the one a workspace
 * main file decides. The catalogs it reads and writes are in the Destination. */
export function SettingsSection({ form }: { form: TransformationForm }) {
  const { values, kind } = form
  const schema = kind.settings_schema as JsonSchema
  const omit = ['reads', 'writes', ...derivedSettings(kind.kind, values.code)]
  const empty = Object.keys(schema.properties ?? {}).every((name) => omit.includes(name))
  return (
    <FormSection title={`${kind.title} settings`}>
      {empty ? (
        <p className="text-muted">Nothing to set: the main file you picked says all it needs.</p>
      ) : (
        <SchemaForm
          // Another kind starts with fields of its own.
          key={kind.kind}
          schema={schema}
          value={values.settings}
          onChange={(settings) => form.change({ settings })}
          omit={omit}
        />
      )}
    </FormSection>
  )
}

/** The cards with where it writes, the account it runs as, and for Python the project's other
 * catalogs it gets. */
export function DestinationSection({ form }: { form: TransformationForm }) {
  const { saved, values, kind } = form
  const place = `${values.catalog}.${values.namespace || 'namespace'}`
  const before = saved && `${saved.catalog}.${saved.namespace}`
  return (
    <>
      <FormSection title="Destination">
        <NamespaceField
          label="Catalog / Default namespace"
          hint={
            kind.kind === 'dbt' ? (
              <>
                Models without a schema of their own land as <code>{place}.model</code>; one with{' '}
                <code>schema: shop_mart</code> lands in <code>{values.catalog}.shop_mart</code>.
              </>
            ) : (
              <>
                A table named alone, as <code>spark.table(&quot;orders&quot;)</code>, is{' '}
                <code>{place}.orders</code>.
              </>
            )
          }
          catalogs={form.catalogs}
          catalog={values.catalog}
          namespace={values.namespace}
          onChange={form.change}
        />
        {before && before !== place && (
          <Banner tone="warn" role="status" className="mb-0 wrap-anywhere">
            The next run writes into {place}. What it wrote into {before} stays.
          </Banner>
        )}
        <RunAsField
          project={form.project}
          value={values.runAs}
          onChange={(runAs) => form.change({ runAs })}
        />
      </FormSection>
      {usesPythonSettings(kind.kind) && <OtherCatalogsSection form={form} />}
    </>
  )
}

type Access = 'none' | 'read' | 'write'

/** The project's other active catalogs, each with what the code does to it. */
function OtherCatalogsSection({ form }: { form: TransformationForm }) {
  const { settings, catalog } = form.values
  const reads = (settings.reads as string[] | undefined) ?? []
  const writes = (settings.writes as string[] | undefined) ?? []
  const accessOf = (name: string): Access =>
    writes.includes(name) ? 'write' : reads.includes(name) ? 'read' : 'none'

  function change(name: string, access: Access) {
    form.change({
      settings: {
        ...settings,
        reads: [...reads.filter((s) => s !== name), ...(access === 'read' ? [name] : [])],
        writes: [...writes.filter((s) => s !== name), ...(access === 'write' ? [name] : [])],
      },
    })
  }

  return (
    <FormSection title="Other catalogs">
      <p className="text-muted">
        It writes <code>{catalog}</code>. Its runs get only the catalogs below besides: writing one
        it only reads fails.
      </p>
      {form.others.length === 0 && (
        <p className="text-muted">The project has no other active catalog.</p>
      )}
      {form.others.map((other) => (
        <Field key={other.sql_name} label={`${other.display_name} (${other.sql_name})`}>
          <Select
            value={accessOf(other.sql_name)}
            onValueChange={(next) => change(other.sql_name, next)}
            options={[
              { value: 'none', label: 'No access' },
              { value: 'read', label: 'Reads' },
              { value: 'write', label: 'Reads and writes' },
            ]}
          />
        </Field>
      ))}
    </FormSection>
  )
}
