import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useRef } from 'react'
import type { Job } from '@/api/client'
import { Icon } from '@/components/Icon'
import { SavedSecretField } from '@/components/SavedSecretField'
import { FormSection } from '@/components/templates/FormPage'
import { NameSection } from '@/components/templates/FormReview'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Field, FieldRow } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Properties, Property } from '@/components/ui/Properties'
import { RadioCards } from '@/components/ui/RadioCards'
import { Select } from '@/components/ui/Select'
import { NamespaceField } from '@/features/catalogs/NamespaceField'
import { AccountAccess } from '@/features/grants/AccountAccess'
import {
  EachRunFields,
  ParameterValueInput,
  RemovableRow,
  RetryFields,
  TriggerFields,
} from '@/features/jobs/JobFields'
import {
  MAX_PARAMETERS,
  publishedFolder,
  withFile,
  withType,
  type JobFormValues,
  type ParameterDraft,
} from '@/features/jobs/jobForm'
import { fileKind, isRunnable, targetKey } from '@/features/jobs/jobs'
import type { JobForm } from '@/features/jobs/useJobForm'
import { RunAsField } from '@/features/service-accounts/RunAs'
import { PARAMETER_TYPES } from '@/features/sharing/endpoints'
import { folderQuery } from '@/features/workspaces/api'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import { SharedWorkspaceField } from '@/features/workspaces/SharedWorkspaceField'

/** The cards of the form that creates or changes a job; those that do not apply to what it runs
 * are left out. `nameError` is what the API said about the display name. */
export function JobSections({ form, nameError }: { form: JobForm; nameError: string | null }) {
  const { values, problems, change } = form
  const { runs } = values
  return (
    <>
      <NameSection
        value={values.displayName}
        error={problems.displayName ?? nameError}
        onChange={(displayName) => change({ displayName })}
      />
      {form.saved ? (
        <SavedRunsSection form={form} saved={form.saved} />
      ) : (
        <RunsSection form={form} />
      )}
      {runs === 'script' && (
        <>
          <ParametersSection form={form} />
          <AccessSection form={form} />
        </>
      )}
      <FormSection title="When it runs">
        <TriggerFields
          triggers={values.triggers}
          upstreams={form.upstreams}
          target={runs === 'script' ? undefined : targetKey(runs, values[runs])}
          onChange={(triggers) => change({ triggers })}
        />
      </FormSection>
      <FormSection title="When a run fails">
        <RetryFields value={values} onChange={change} />
      </FormSection>
    </>
  )
}

const RUNS: { value: JobFormValues['runs']; title: string; hint: string }[] = [
  {
    value: 'script',
    title: 'Python file or notebook',
    hint: 'Your own code: a report, a check, a model, or tables of its own.',
  },
  {
    value: 'ingestion',
    title: 'Ingestion',
    hint: 'Loads the tables of an ingestion of this project.',
  },
  {
    value: 'transformation',
    title: 'Transformation',
    hint: 'Runs a transformation of this project.',
  },
]

function RunsSection({ form }: { form: JobForm }) {
  const { values, problems, ingestion, transformation } = form
  return (
    <FormSection title="What it runs">
      <RadioCards
        label="What it runs"
        value={values.runs}
        onValueChange={form.changeRuns}
        options={RUNS}
      />
      {values.runs === 'script' && (
        <>
          <CodeSourceField form={form} />
          <CodeFields form={form} />
        </>
      )}
      {values.runs === 'ingestion' && (
        <>
          <TargetField
            label="Ingestion"
            targets={form.ingestions}
            value={values.ingestion}
            error={problems.target}
            onChange={(id) => form.changeTarget('ingestion', id)}
          />
          {ingestion ? (
            <TargetRunFields form={form} />
          ) : (
            <p className="inline-links text-muted">
              This project has none yet.{' '}
              <Link to="/p/$project/ingestions/new" params={{ project: form.project }}>
                Create an ingestion
              </Link>{' '}
              first.
            </p>
          )}
        </>
      )}
      {values.runs === 'transformation' && (
        <>
          <TargetField
            label="Transformation"
            hint="One transformation can have several jobs, each with its own settings."
            targets={form.transformations}
            value={values.transformation}
            error={problems.target}
            onChange={(id) => form.changeTarget('transformation', id)}
          />
          {transformation ? (
            <TargetRunFields form={form} />
          ) : (
            <p className="inline-links text-muted">
              This project has none yet.{' '}
              <Link to="/p/$project/transformations/new" params={{ project: form.project }}>
                Create a transformation
              </Link>{' '}
              first.
            </p>
          )}
        </>
      )}
    </FormSection>
  )
}

/** What a saved job runs. What kind of thing that is, and where its code comes from, stay. */
function SavedRunsSection({ form, saved }: { form: JobForm; saved: Job }) {
  const { runs, code } = form.values
  if (runs !== 'script') {
    return (
      <FormSection title="What it runs">
        <Properties>
          <Property label="Runs">
            {runs === 'ingestion' ? 'Ingestion' : 'Transformation'} {saved.target.display_name}
          </Property>
        </Properties>
        <TargetRunFields form={form} />
      </FormSection>
    )
  }
  const isGit = code.from === 'git'
  return (
    <FormSection title="What it runs">
      <Properties columns={2}>
        <Property label="Runs">{fileKind(isGit ? code.gitFile.trim() : code.file)}</Property>
        <Property label="Code from">{isGit ? 'Git' : 'Workspace'}</Property>
      </Properties>
      <CodeFields form={form} />
      {!isGit && code.file && form.isCodeMoved && (
        <Banner tone="info" role="status" className="mb-0">
          Runs use the new code once you publish it.
        </Banner>
      )}
    </FormSection>
  )
}

/** What each run of the picked ingestion or transformation does. */
function TargetRunFields({ form }: { form: JobForm }) {
  const { values, problems, ingestion, transformation } = form
  const target =
    values.runs === 'ingestion'
      ? ingestion && { ingestion }
      : transformation && { transformation }
  return (
    target && (
      <EachRunFields
        target={target}
        value={values.each}
        tablesError={problems.tables}
        onChange={form.changeEach}
      />
    )
  )
}

function TargetField({
  label,
  hint,
  targets,
  value,
  error,
  onChange,
}: {
  label: string
  hint?: string
  targets: { id: string; display_name: string }[]
  value: string
  error?: string
  onChange: (id: string) => void
}) {
  return (
    <Field label={label} hint={hint} error={error}>
      <Select
        value={value}
        onValueChange={onChange}
        disabled={targets.length === 0}
        placeholder={`No ${label.toLowerCase()} yet`}
        options={targets.map(({ id, display_name }) => ({ value: id, label: display_name }))}
      />
    </Field>
  )
}

function CodeSourceField({ form }: { form: JobForm }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="font-medium">Code from</span>
      <RadioCards
        label="Code from"
        columns={2}
        value={form.values.code.from}
        onValueChange={(from) => form.changeCode({ from })}
        options={[
          {
            value: 'workspace',
            title: 'Workspace',
            hint: 'Runs take the version published last. Edits wait until you publish them.',
          },
          {
            value: 'git',
            title: 'Git',
            hint: 'A branch or tag. Each run takes its latest commit.',
          },
        ]}
      />
    </div>
  )
}

function CodeFields({ form }: { form: JobForm }) {
  const { problems, changeCode } = form
  const { code } = form.values
  if (code.from === 'git') {
    return <GitFields form={form} />
  }
  return (
    <>
      <SharedWorkspaceField
        project={form.project}
        value={code.workspace}
        // Another workspace has other files.
        onChange={(workspace) => changeCode({ workspace, file: '', folder: null })}
      />
      <MainFilePicker
        key={code.workspace}
        label="File"
        project={form.project}
        workspace={code.workspace}
        accepts={isRunnable}
        hint="Python files and notebooks. A notebook runs its cells in order, and each run keeps the executed notebook."
        error={problems.file}
        folder=""
        value={code.file}
        onChange={(file) => changeCode(withFile(code, file))}
      />
      {code.file && <FolderField form={form} />}
    </>
  )
}

// The whole workspace, in the select: '' would show as nothing picked.
const WHOLE = '/'

/** The folder that is published with the picked file: the one it is in, or all of them. A job
 * made through the API may publish one between. */
function FolderField({ form }: { form: JobForm }) {
  const { code } = form.values
  const folder = publishedFolder(code)
  const own = publishedFolder({ ...code, folder: null })
  const saved = form.saved?.script?.code
  const between =
    saved?.kind === 'workspace' && saved.folder && own.startsWith(`${saved.folder}/`)
      ? saved.folder
      : null
  const { data } = useQuery(
    folderQuery({ project: form.project, id: code.workspace }, folder && `${folder}/`),
  )
  const hasPackages = data?.entries.some(({ name }) => name === 'requirements.txt')
  return (
    <Field
      label="Folder to publish"
      hint={
        <>
          The code can import what is in it.{' '}
          {hasPackages ? (
            <>
              The packages of its <code>requirements.txt</code> are installed.
            </>
          ) : (
            <>
              A <code>requirements.txt</code> at its top would add packages.
            </>
          )}
        </>
      }
    >
      <Select
        value={folder || WHOLE}
        onValueChange={(next) =>
          form.changeCode({ folder: next === own ? null : next === WHOLE ? '' : next })
        }
        options={[
          ...(own ? [{ value: own, label: `${own}/` }] : []),
          ...(between ? [{ value: between, label: `${between}/` }] : []),
          { value: WHOLE, label: 'The whole workspace' },
        ]}
      />
    </Field>
  )
}

function GitFields({ form }: { form: JobForm }) {
  const { changeCode } = form
  const { code } = form.values
  return (
    <>
      <Field label="Repository">
        <Input
          required
          pattern="\s*https?:\/\/\S+\s*"
          title="Enter an address that starts with https:// or http://."
          maxLength={500}
          autoComplete="off"
          spellCheck={false}
          placeholder="https://github.com/team/reports.git"
          value={code.url}
          onChange={(event) => changeCode({ url: event.target.value })}
        />
      </Field>
      <FieldRow>
        <Field label="Branch or tag" hint="Each run takes its latest commit.">
          <Input
            required
            pattern="\s*[A-Za-z0-9._][A-Za-z0-9._\/\-]*\s*"
            title="Enter the name of a branch or tag."
            maxLength={255}
            autoComplete="off"
            spellCheck={false}
            value={code.ref}
            onChange={(event) => changeCode({ ref: event.target.value })}
          />
        </Field>
        <Field label="File" hint="A .py or .ipynb file, from the top of the repository.">
          <Input
            required
            pattern="\s*[^\/\s].*\.(py|ipynb)\s*"
            title="Enter the path of a .py or .ipynb file, without a / in front."
            maxLength={1024}
            autoComplete="off"
            spellCheck={false}
            placeholder="reports/daily.py"
            value={code.gitFile}
            onChange={(event) => changeCode({ gitFile: event.target.value })}
          />
        </Field>
      </FieldRow>
      <SavedSecretField
        label="Access token"
        hint="Only for a private repository. Stored encrypted."
        has={form.saved?.script?.has_code_secret ?? false}
        isMoved={form.isRepositoryMoved}
        value={code.token}
        remove={code.removeToken}
        onChange={(token, removeToken) => changeCode({ token, removeToken })}
      />
    </>
  )
}

function ParametersSection({ form }: { form: JobForm }) {
  const { parameters } = form.values
  const add = useRef<HTMLButtonElement>(null)

  function change(index: number, parameter: ParameterDraft) {
    form.change({ parameters: parameters.map((other, i) => (i === index ? parameter : other)) })
  }

  return (
    <FormSection title="Parameters">
      <p className="text-muted">
        Values the code reads as <code>ternakdata.parameters[&quot;name&quot;]</code>.
      </p>
      {parameters.map((parameter, index) => {
        const { name, type } = parameter
        const problems = form.problems.parameters[index]
        return (
          <RemovableRow
            key={index}
            label={name || `Parameter ${index + 1}`}
            remove="Remove parameter"
            onRemove={() => {
              form.change({ parameters: parameters.filter((_, i) => i !== index) })
              add.current?.focus()
            }}
          >
            <div className="grid gap-3 sm:grid-cols-[1fr_10rem_1fr]">
              <Field label="Name" error={problems?.name}>
                <Input
                  className="font-mono"
                  maxLength={63}
                  autoComplete="off"
                  spellCheck={false}
                  value={name}
                  onChange={(event) => change(index, { ...parameter, name: event.target.value })}
                />
              </Field>
              <Field label="Type">
                <Select
                  value={type}
                  onValueChange={(next) => change(index, withType(parameter, next))}
                  options={PARAMETER_TYPES}
                />
              </Field>
              <Field label="Value" error={problems?.value}>
                <ParameterValueInput
                  parameter={parameter}
                  onChange={(value) => change(index, { ...parameter, value })}
                />
              </Field>
            </div>
          </RemovableRow>
        )
      })}
      <Button
        ref={add}
        type="button"
        variant="quiet"
        disabled={parameters.length >= MAX_PARAMETERS}
        onClick={() =>
          form.change({ parameters: [...parameters, { name: '', type: 'string', value: '' }] })
        }
      >
        <Icon name="plus" />
        Add parameter
      </Button>
    </FormSection>
  )
}

function AccessSection({ form }: { form: JobForm }) {
  const { values, problems, runAs } = form
  const place = values.catalog && `${values.catalog}.${values.namespace.trim() || 'namespace'}`
  return (
    <FormSection title="Access">
      <RunAsField
        project={form.project}
        value={values.runAs}
        error={problems.runAs}
        hint="The service account every run runs as, whoever or whatever starts it. It decides which data the code reaches."
        onChange={(account) => form.change({ runAs: account })}
      />
      {runAs && <AccountAccess project={form.project} account={runAs} />}
      <NamespaceField
        label="Default catalog / namespace"
        optional
        hint={
          place ? (
            <>
              <code>spark.table(&quot;orders&quot;)</code> is <code>{place}.orders</code>. This only
              completes names and gives no access.
            </>
          ) : (
            <>
              Without one, the code names tables in full:{' '}
              <code>spark.table(&quot;lab.shop.orders&quot;)</code>.
            </>
          )
        }
        error={problems.namespace}
        catalogs={form.catalogs}
        catalog={values.catalog}
        namespace={values.namespace}
        onChange={form.change}
      />
    </FormSection>
  )
}
