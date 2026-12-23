import { SchemaForm } from '@/components/SchemaForm'
import { SavedSecretField } from '@/components/SavedSecretField'
import { FormSection } from '@/components/templates/FormPage'
import { Banner } from '@/components/ui/Banner'
import { Properties, Property } from '@/components/ui/Properties'
import { RadioCards } from '@/components/ui/RadioCards'
import { NamespaceField } from '@/features/catalogs/NamespaceField'
import { GrantOfferField } from '@/features/grants/MissingGrants'
import { RunAsField } from '@/features/service-accounts/RunAs'
import { derivedSettings, isProjectFile } from '@/features/transformations/transformationForm'
import type { TransformationForm } from '@/features/transformations/useTransformationForm'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import { SharedWorkspaceField } from '@/features/workspaces/SharedWorkspaceField'
import type { JsonSchema } from '@/lib/jsonSchema'

// What each code source means for runs.
const SOURCE_HINTS: Record<string, string> = {
  git: 'A branch or tag of a Git repository: each run takes its latest commit.',
  workspace:
    'A folder of a shared workspace of the project: runs take the version published last.',
}

/** The card with where its code is. Once saved, the kind of place stays. */
export function CodeSection({ form }: { form: TransformationForm }) {
  const { saved, source, sources } = form
  return (
    <FormSection title="dbt project">
      {saved ? (
        <Properties>
          <Property label="Code from">{source.title}</Property>
        </Properties>
      ) : (
        <RadioCards
          label="Code from"
          columns={2}
          value={source.kind}
          onValueChange={form.changeSource}
          options={sources.map((s) => ({ value: s.kind, title: s.title, hint: SOURCE_HINTS[s.kind] }))}
        />
      )}
      <CodeFields form={form} />
    </FormSection>
  )
}

/** The code source's settings, from its JSON Schema, and its secret, if it takes one. For
 * code in a workspace, that is picked first, and its main file on a tree. */
function CodeFields({ form }: { form: TransformationForm }) {
  const { values, source } = form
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
          accepts={isProjectFile}
          hint="The project's dbt_project.yml."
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
  return (
    <SavedSecretField
      label={secret.label}
      hint={`${secret.description}. Stored encrypted.`}
      has={saved?.has_code_secret ?? false}
      // As the control plane decides for Git: a token is kept for the same repository only.
      isMoved={saved?.code.kind === 'git' && values.code.url !== saved.code.url}
      value={values.secret}
      remove={values.removeSecret}
      onChange={(next, removeSecret) => form.change({ secret: next, removeSecret })}
    />
  )
}

/** The card with dbt's settings, from their JSON Schema, without the one a workspace main file
 * decides. */
export function SettingsSection({ form }: { form: TransformationForm }) {
  const { values, kind } = form
  const schema = kind.settings_schema as JsonSchema
  const omit = derivedSettings(values.code)
  const empty = Object.keys(schema.properties ?? {}).every((name) => omit.includes(name))
  return (
    <FormSection title={`${kind.title} settings`}>
      {empty ? (
        <p className="text-muted">Nothing to set: the main file you picked says all it needs.</p>
      ) : (
        <SchemaForm
          schema={schema}
          value={values.settings}
          onChange={(settings) => form.change({ settings })}
          omit={omit}
        />
      )}
    </FormSection>
  )
}

/** The card with where it writes and the account it runs as. */
export function DestinationSection({ form }: { form: TransformationForm }) {
  const { saved, values } = form
  const place = `${values.catalog}.${values.namespace || 'namespace'}`
  const before = saved && `${saved.catalog}.${saved.namespace}`
  return (
    <FormSection title="Destination">
      <NamespaceField
        label="Catalog / Default namespace"
        hint={
          <>
            Models without a schema of their own land as <code>{place}.model</code>; one with{' '}
            <code>schema: shop_mart</code> lands in <code>{values.catalog}.shop_mart</code>.
          </>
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
      <GrantOfferField offer={form.offer} account={form.runAs?.name} />
    </FormSection>
  )
}
