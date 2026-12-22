import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import { FormSection } from '@/components/templates/FormPage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Field, FieldRow } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { PATH_PART, PathControl } from '@/components/ui/PathControl'
import { Properties, Property } from '@/components/ui/Properties'
import { RadioCards } from '@/components/ui/RadioCards'
import { Select } from '@/components/ui/Select'
import { can } from '@/features/connections/api'
import { itemsByMode, placeOf, type ReadsFrom } from '@/features/ingestions/ingestionForm'
import { PythonSourceFields } from '@/features/ingestions/PythonSourceFields'
import { NO_CONNECTION, pythonMainPath } from '@/features/ingestions/pythonSource'
import { SourceFields } from '@/features/ingestions/SourceFields'
import type { IngestionForm } from '@/features/ingestions/useIngestionForm'
import { cn } from '@/lib/cn'
import { schemaPairs, titleOf, type JsonSchema } from '@/lib/jsonSchema'

const READS: { value: ReadsFrom; title: string; hint: string }[] = [
  {
    value: 'connection',
    title: 'A connection',
    hint: 'Tables of a database, a REST API or files in a bucket.',
  },
  {
    value: 'volume',
    title: 'Files of a volume',
    hint: 'CSV, JSON or Parquet files already in this project.',
  },
  {
    value: 'python',
    title: 'Python code',
    hint: 'A function in the shared workspace that yields the rows.',
  },
]

/** The card with the ingestion's name. */
export function NameSection({
  form,
  error,
  onChange,
}: {
  form: IngestionForm
  /** What the API said about the name. */
  error: string | null
  onChange: (name: string) => void
}) {
  return (
    <FormSection title="General">
      <Field
        label="Display name"
        error={error}
        hint={!form.saved && 'Suggested from what it reads. You can change it later.'}
      >
        <Input
          required
          maxLength={100}
          value={form.values.displayName}
          onChange={(event) => onChange(event.target.value)}
        />
      </Field>
    </FormSection>
  )
}

/** The card with what it reads. Once saved, only which connection or volume can change. */
export function SourceSection({ form }: { form: IngestionForm }) {
  const { values, saved } = form
  const picked =
    values.from === 'volume' ? <SourceVolumeField form={form} /> : <ConnectionField form={form} />
  return (
    <FormSection title="Source">
      {saved ? (
        <FieldRow>
          <Properties>
            <Property label="Reads from">
              {READS.find((reads) => reads.value === values.from)?.title}
            </Property>
          </Properties>
          {picked}
        </FieldRow>
      ) : (
        <>
          <RadioCards
            label="Reads from"
            value={values.from}
            onValueChange={form.readFrom}
            options={READS}
          />
          {picked}
        </>
      )}
    </FormSection>
  )
}

function ConnectionField({ form }: { form: IngestionForm }) {
  const { project, values, connections, connectors } = form
  const code = values.from === 'python'
  const create = (
    <Link to="/p/$project/connections/new" params={{ project }}>
      Create connection
    </Link>
  )
  if (!code && connections.length === 0) {
    return (
      <Banner tone="info" className="mb-0">
        This project has no connection to read. {create}
      </Banner>
    )
  }
  return (
    <Field
      label="Connection"
      optional={code}
      hint={
        code
          ? 'Its settings and its secret go to the function. The secret never reaches the log.'
          : !form.saved && <>Not here yet? {create}</>
      }
    >
      <Select
        value={values.connection}
        onValueChange={form.readConnection}
        options={[
          ...(code ? [{ value: NO_CONNECTION, label: 'None' }] : []),
          ...connections.map((c) => ({
            value: c.id,
            label: `${c.display_name} (${connectors.find((k) => k.kind === c.kind)?.title ?? c.kind})`,
          })),
        ]}
      />
    </Field>
  )
}

function SourceVolumeField({ form }: { form: IngestionForm }) {
  const { values, sourceVolumes } = form
  if (sourceVolumes.length === 0) {
    return (
      <NoVolume project={form.project} loading={form.loadingVolumes.source}>
        No catalog has a volume.
      </NoVolume>
    )
  }
  return (
    <Field label="Volume" hint="Each run reads the files new or changed since the last.">
      <Select
        value={values.sourceVolume}
        onValueChange={(sourceVolume) => form.change({ sourceVolume })}
        options={sourceVolumes.map((name) => ({ value: name, label: name }))}
      />
    </Field>
  )
}

function NoVolume({
  project,
  loading,
  children,
}: {
  project: string
  loading: boolean
  children: ReactNode
}) {
  if (loading) {
    return <p className="text-muted">Loading the volumes…</p>
  }
  return (
    <Banner tone="info" className="mb-0">
      {children} Create one in the{' '}
      <Link to="/p/$project/catalog" params={{ project }}>
        catalog explorer
      </Link>{' '}
      first.
    </Banner>
  )
}

/** The card with the data it copies and how, or the code that gives it. */
export function DataSection({ form }: { form: IngestionForm }) {
  const { project, values, connector } = form
  if (!connector) {
    return values.from === 'python' ? (
      <FormSection title="Code">
        <PythonSourceFields
          project={project}
          source={values.python}
          onChange={(python) => form.change({ python })}
        />
      </FormSection>
    ) : null
  }
  const from =
    values.from === 'volume' ? values.sourceVolume.split('.')[2] : form.connection?.display_name
  const schema = connector.source_schema as JsonSchema
  const noun = titleOf(connector.source_items, schema.properties?.[connector.source_items] ?? {})
  const picker = can(connector, 'list_objects') && !form.files
  return (
    <FormSection
      title={`${picker ? noun : 'Data'} of ${from}`}
      aside={picker && `${form.items.length} selected`}
    >
      <SourceFields
        // Another connection or volume is read anew.
        key={values.connection || values.sourceVolume}
        connector={connector}
        project={project}
        connection={values.connection}
        source={values.source}
        onChange={(source) => form.change({ source })}
      />
    </FormSection>
  )
}

/** The card with where it writes: a namespace for tables, a folder of a volume for files. */
export function DestinationSection({ form }: { form: IngestionForm }) {
  const { values, files, saved, volumes } = form
  const place = placeOf(form.request)
  const before = saved && placeOf(saved)
  const catalog = (
    <Select
      aria-label="Catalog"
      className={PATH_PART}
      value={values.catalog}
      onValueChange={(next) => form.change({ catalog: next, volume: '' })}
      options={form.catalogs.map((c) => ({ value: c.sql_name, label: c.display_name }))}
    />
  )
  return (
    <FormSection title="Destination">
      {files ? (
        <>
          <Field label="Catalog / Volume" hint="Files are copied into it, keeping their paths.">
            <PathControl>
              {catalog}
              <Select
                className={cn(PATH_PART, 'w-full')}
                disabled={volumes.length === 0}
                placeholder="No volume"
                value={values.volume}
                onValueChange={(volume) => form.change({ volume })}
                options={volumes.map((name) => ({ value: name, label: name }))}
              />
            </PathControl>
          </Field>
          {volumes.length === 0 && (
            <NoVolume project={form.project} loading={form.loadingVolumes.destination}>
              This catalog has no volume.
            </NoVolume>
          )}
          <Field label="Folder" optional>
            <Input
              maxLength={900}
              placeholder="landing/shop"
              value={values.folder}
              onChange={(event) => form.change({ folder: event.target.value })}
            />
          </Field>
        </>
      ) : (
        <Field label="Catalog / Namespace" hint="A new namespace is created on the first run.">
          <PathControl>
            {catalog}
            <Input
              className={cn(PATH_PART, 'w-full')}
              required
              pattern="[A-Za-z_][A-Za-z0-9_]*"
              title="Use letters, digits and underscores, and start with a letter."
              maxLength={63}
              autoComplete="off"
              spellCheck={false}
              value={values.namespace}
              onChange={(event) => form.change({ namespace: event.target.value })}
            />
          </PathControl>
        </Field>
      )}
      <WhatItWrites form={form} place={place} />
      {before && before.replace(/\/$/, '') !== place.replace(/\/$/, '') && (
        <Banner tone="warn" role="status" className="mb-0 wrap-anywhere">
          The next run copies every {files ? 'file' : 'row'} again, into {place}. The{' '}
          {files ? 'files' : 'tables'} in {before} stay.
        </Banner>
      )}
    </FormSection>
  )
}

/** How many names WhatItWrites lists before it says "and 14 more". */
const LISTED = 10

function WhatItWrites({ form, place }: { form: IngestionForm; place: string }) {
  if (form.values.from === 'python') {
    return <p className="text-sm text-muted">The code names the tables it writes there.</p>
  }
  const names = form.items.map((item) => item.name).filter(Boolean)
  if (names.length === 0) {
    return null
  }
  return (
    <div className="flex flex-col gap-1">
      <span className="text-sm text-muted">
        {form.files ? 'Folders it will write' : 'Tables it will write'}
      </span>
      <ul className="m-0 list-none p-0 wrap-anywhere">
        {names.slice(0, LISTED).map((name, index) => (
          <li key={index}>{form.files ? `${place}${name}/` : `${place}.${name}`}</li>
        ))}
        {names.length > LISTED && (
          <li className="text-muted">and {names.length - LISTED} more</li>
        )}
      </ul>
    </div>
  )
}

type Pairs = { label: string; text: string }[]

/** The card with all that was chosen, and a way back to each step. */
export function SummarySection({
  form,
  onEdit,
}: {
  form: IngestionForm
  /** Goes to the step of that index. */
  onEdit: (step: number) => void
}) {
  const parts = summaryOf(form)
  return (
    <FormSection title="Summary">
      {parts.map(({ title, pairs }, index) => (
        <div
          key={title}
          className={cn(
            'flex items-start justify-between gap-4',
            index > 0 && 'border-t border-border pt-4',
          )}
        >
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <h3 className="m-0">{title}</h3>
            <Properties columns={2}>
              {pairs.map(({ label, text }) => (
                <Property key={label} label={label}>
                  {text}
                </Property>
              ))}
            </Properties>
          </div>
          <Button
            type="button"
            variant="link"
            aria-label={`Edit ${title.toLowerCase()}`}
            onClick={() => onEdit(index)}
          >
            Edit
          </Button>
        </div>
      ))}
    </FormSection>
  )
}

function summaryOf(form: IngestionForm): { title: string; pairs: Pairs }[] {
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
  ]
  return [
    { title: 'Source', pairs: source },
    { title: connector ? 'Data' : 'Code', pairs: data },
    { title: 'Destination', pairs: destination },
  ]
}
