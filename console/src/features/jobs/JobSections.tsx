import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useRef } from 'react'
import { Icon } from '@/components/Icon'
import { SecretField } from '@/components/SecretField'
import { FormSection } from '@/components/templates/FormPage'
import { NameSection } from '@/components/templates/FormReview'
import { Button } from '@/components/ui/Button'
import { Field, FieldRow } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { RadioCards } from '@/components/ui/RadioCards'
import { Select } from '@/components/ui/Select'
import { NamespaceField } from '@/features/catalogs/NamespaceField'
import { AccountAccess } from '@/features/grants/AccountAccess'
import { EachRunFields, RemovableRow, RetryFields, TriggerFields } from '@/features/jobs/JobFields'
import {
  MAX_PARAMETERS,
  publishedFolder,
  withType,
  type JobFormValues,
  type ParameterDraft,
} from '@/features/jobs/jobForm'
import { isRunnable, targetKey } from '@/features/jobs/jobs'
import type { JobForm } from '@/features/jobs/useJobForm'
import { RunAsField } from '@/features/service-accounts/RunAs'
import { PARAMETER_TYPES } from '@/features/sharing/endpoints'
import { folderQuery } from '@/features/workspaces/api'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import { SharedWorkspaceField } from '@/features/workspaces/SharedWorkspaceField'

/** The cards of the form that creates a job; those that do not apply to what it runs are left
 * out. `nameError` is what the API said about the display name. */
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
      <RunsSection form={form} />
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
      {values.runs === 'script' && <CodeFields form={form} />}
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
            <EachRunFields
              target={{ ingestion }}
              value={values.each}
              tablesError={problems.tables}
              onChange={form.changeEach}
            />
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
            <EachRunFields
              target={{ transformation }}
              value={values.each}
              onChange={form.changeEach}
            />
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

function CodeFields({ form }: { form: JobForm }) {
  const { problems, changeCode } = form
  const { code } = form.values
  return (
    <>
      <div className="flex flex-col gap-1">
        <span className="font-medium">Code from</span>
        <RadioCards
          label="Code from"
          columns={2}
          value={code.from}
          onValueChange={(from) => changeCode({ from })}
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
      {code.from === 'workspace' ? (
        <>
          <SharedWorkspaceField
            project={form.project}
            value={code.workspace}
            // Another workspace has other files.
            onChange={(workspace) => changeCode({ workspace, file: '', whole: false })}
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
            onChange={(file) => changeCode({ file })}
          />
          {code.file && <FolderField form={form} />}
        </>
      ) : (
        <GitFields form={form} />
      )}
    </>
  )
}

const FOLDER = 'folder'
const WHOLE = 'whole'

/** The folder that is published with the picked file: the one it is in, or all of them. */
function FolderField({ form }: { form: JobForm }) {
  const { code } = form.values
  const folder = publishedFolder(code)
  const own = publishedFolder({ ...code, whole: false })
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
        value={own === '' || code.whole ? WHOLE : FOLDER}
        onValueChange={(next) => form.changeCode({ whole: next === WHOLE })}
        options={[
          ...(own === '' ? [] : [{ value: FOLDER, label: `${own}/` }]),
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
      <SecretField
        label="Access token"
        required={false}
        hint="Only for a private repository. Stored encrypted."
        value={code.token}
        onChange={(token) => changeCode({ token })}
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
        const { name, type, value } = parameter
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
                {type === 'boolean' ? (
                  <Select
                    value={value}
                    onValueChange={(next) => change(index, { ...parameter, value: next })}
                    options={[
                      { value: 'true', label: 'true' },
                      { value: 'false', label: 'false' },
                    ]}
                  />
                ) : (
                  <Input
                    type={type === 'date' ? 'date' : 'text'}
                    inputMode={
                      type === 'integer' ? 'numeric' : type === 'number' ? 'decimal' : undefined
                    }
                    value={value}
                    onChange={(event) => change(index, { ...parameter, value: event.target.value })}
                  />
                )}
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
