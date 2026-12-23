import { useId, useRef, type ReactNode } from 'react'
import type { Ingestion, Transformation } from '@/api/client'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Checkbox'
import { Field, FieldRow, Fieldset } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { Tooltip } from '@/components/ui/Tooltip'
import {
  MAX_TRIGGERS,
  newSchedule,
  type Command,
  type EachRun,
  type ParameterDraft,
  type RunPlan,
  type TriggerDraft,
} from '@/features/jobs/jobForm'
import { TIMEZONES, type TargetKey } from '@/features/jobs/jobs'
import type { TargetOption } from '@/features/jobs/useJobTargets'
import { ParameterFields } from '@/features/transformations/ParameterFields'
import { parametersOf } from '@/features/transformations/parameters'

// The fields that the form creating a job, the job's settings and its dialogs share.

/** What each run of an ingestion or a transformation does: its tables, its dbt command or its
 * parameter values. */
export function EachRunFields({
  target,
  value,
  tablesError,
  onChange,
}: {
  target: { ingestion: Ingestion } | { transformation: Transformation }
  value: EachRun
  tablesError?: string
  onChange: (changed: Partial<EachRun>) => void
}) {
  if ('ingestion' in target) {
    return (
      <TableFields
        all={target.ingestion.tables}
        value={value}
        error={tablesError}
        onChange={onChange}
      />
    )
  }
  const { transformation } = target
  if (transformation.kind === 'dbt') {
    return <DbtFields value={value} onChange={onChange} />
  }
  const parameters = parametersOf(transformation)
  return parameters.length > 0 ? (
    <ParameterFields
      parameters={parameters}
      values={value.values}
      onChange={(values) => onChange({ values })}
    />
  ) : (
    <p className="text-muted">It has no parameters: each run runs it as it is.</p>
  )
}

function TableFields({
  all,
  value: { tables, fullRefresh },
  error,
  onChange,
}: {
  all: string[]
  value: EachRun
  error?: string
  onChange: (changed: Partial<EachRun>) => void
}) {
  return (
    <>
      <Fieldset legend="Tables" className="gap-2" error={error}>
        <Checkbox
          checked={tables === null}
          onCheckedChange={(checked) => onChange({ tables: checked ? null : all })}
        >
          All the ingestion&apos;s tables, as it has them at each run
        </Checkbox>
        {tables !== null &&
          all.map((name) => (
            <Checkbox
              key={name}
              checked={tables.includes(name)}
              onCheckedChange={(checked) =>
                onChange({
                  tables: all.filter((n) => (n === name ? checked : tables.includes(n))),
                })
              }
            >
              <code>{name}</code>
            </Checkbox>
          ))}
      </Fieldset>
      <Checkbox
        checked={fullRefresh}
        onCheckedChange={(checked) => onChange({ fullRefresh: checked })}
      >
        Full refresh every run: empty the tables and copy every row again
      </Checkbox>
    </>
  )
}

function DbtFields({
  value: { command, select, exclude, fullRefresh },
  onChange,
}: {
  value: EachRun
  onChange: (changed: Partial<EachRun>) => void
}) {
  return (
    <>
      <Field label="dbt command">
        <Select
          value={command}
          onValueChange={(next: Command) => onChange({ command: next })}
          options={[
            { value: 'build', label: 'build: models, tests, seeds and snapshots' },
            { value: 'run', label: 'run: models only' },
            { value: 'test', label: 'test: tests only' },
          ]}
        />
      </Field>
      <FieldRow>
        <Field
          label="Select"
          hint={
            <>
              dbt <code>--select</code>, separated by spaces: <code>fct_sales+</code>,{' '}
              <code>tag:daily</code>, <code>path:models/mart</code>
            </>
          }
        >
          <Input
            value={select}
            placeholder="all nodes"
            onChange={(event) => onChange({ select: event.target.value })}
          />
        </Field>
        <Field label="Exclude">
          <Input
            value={exclude}
            placeholder="nothing"
            onChange={(event) => onChange({ exclude: event.target.value })}
          />
        </Field>
      </FieldRow>
      {command !== 'test' && (
        <Checkbox
          checked={fullRefresh}
          onCheckedChange={(checked) => onChange({ fullRefresh: checked })}
        >
          Full refresh every run: rebuild incremental models from scratch
        </Checkbox>
      )}
    </>
  )
}

/** A job's schedules, and the targets it runs after. */
export function TriggerFields({
  triggers,
  upstreams,
  target,
  onChange,
}: {
  triggers: TriggerDraft[]
  /** What the job can run after. */
  upstreams: TargetOption[]
  /** What the job itself runs: not offered first. */
  target?: TargetKey
  onChange: (triggers: TriggerDraft[]) => void
}) {
  const timezones = useId()
  const add = useRef<HTMLButtonElement>(null)
  const upstream = upstreams.find(({ key }) => key !== target) ?? upstreams[0]
  const full = triggers.length >= MAX_TRIGGERS

  function change(index: number, trigger: TriggerDraft) {
    onChange(triggers.map((other, i) => (i === index ? trigger : other)))
  }

  return (
    <>
      {triggers.length === 0 && (
        <p className="text-muted">No triggers: the job runs only when someone starts it.</p>
      )}
      <datalist id={timezones}>
        {TIMEZONES.map((zone) => (
          <option key={zone} value={zone} />
        ))}
      </datalist>
      {triggers.map((trigger, index) => (
        <RemovableRow
          key={index}
          remove={trigger.kind === 'schedule' ? 'Remove schedule' : 'Remove run after another'}
          onRemove={() => {
            onChange(triggers.filter((_, i) => i !== index))
            add.current?.focus()
          }}
        >
          {trigger.kind === 'schedule' ? (
            <FieldRow>
              <Field label="On the schedule">
                <Input
                  required
                  className="font-mono"
                  maxLength={100}
                  value={trigger.cron}
                  onChange={(event) => change(index, { ...trigger, cron: event.target.value })}
                />
              </Field>
              <Field label="Time zone">
                <Input
                  required
                  list={timezones}
                  value={trigger.timezone}
                  onChange={(event) => change(index, { ...trigger, timezone: event.target.value })}
                />
              </Field>
            </FieldRow>
          ) : (
            <Field label="After a successful run of">
              <Select
                value={trigger.target}
                onValueChange={(next) => change(index, { kind: 'after', target: next })}
                options={upstreams.map(({ key, label }) => ({ value: key, label }))}
              />
            </Field>
          )}
        </RemovableRow>
      ))}
      {triggers.some(({ kind }) => kind === 'schedule') && (
        <p className="text-sm text-muted">
          A schedule is minute, hour, day of month, month and day of week: <code>0 2 * * *</code>{' '}
          is 02:00 every day, <code>*/15 * * * *</code> every quarter hour,{' '}
          <code>30 6 * * MON-FRI</code> 06:30 on weekdays. Or <code>@hourly</code>,{' '}
          <code>@daily</code>, <code>@weekly</code>, <code>@monthly</code>. A time missed while the
          orchestrator was down is skipped.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          ref={add}
          type="button"
          variant="quiet"
          disabled={full}
          onClick={() => onChange([...triggers, newSchedule()])}
        >
          <Icon name="plus" />
          Add a schedule
        </Button>
        <Button
          type="button"
          variant="quiet"
          disabled={full || !upstream}
          onClick={() => onChange([...triggers, { kind: 'after', target: upstream.key }])}
        >
          <Icon name="plus" />
          Add a run after another
        </Button>
      </div>
    </>
  )
}

/** A row of fields that can be taken out, by a button at its end. */
export function RemovableRow({
  label,
  remove,
  onRemove,
  children,
}: {
  /** The row's name, when its fields do not say what it is. */
  label?: string
  /** What the button does: "Remove schedule". */
  remove: string
  onRemove: () => void
  children: ReactNode
}) {
  return (
    <div role={label && 'group'} aria-label={label} className="flex items-start gap-3">
      <div className="min-w-0 flex-1">{children}</div>
      <Tooltip label={remove}>
        <Button
          type="button"
          variant="quiet"
          iconOnly
          aria-label={remove}
          // Beside the control, under the line of its label.
          className="mt-[calc(1lh+4px)]"
          onClick={onRemove}
        >
          <Icon name="close" />
        </Button>
      </Tooltip>
    </div>
  )
}

/** The value of a parameter, as its type asks. */
export function ParameterValueInput({
  parameter: { type, value },
  onChange,
}: {
  parameter: ParameterDraft
  onChange: (value: string) => void
}) {
  if (type === 'boolean') {
    return (
      <Select
        value={value}
        onValueChange={onChange}
        options={[
          { value: 'true', label: 'true' },
          { value: 'false', label: 'false' },
        ]}
      />
    )
  }
  return (
    <Input
      type={type === 'date' ? 'date' : 'text'}
      inputMode={type === 'integer' ? 'numeric' : type === 'number' ? 'decimal' : undefined}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  )
}

/** Whether, and when, a failed run is tried again. */
export function RetryFields({
  value: { retries, retryDelay },
  onChange,
}: {
  value: Pick<RunPlan, 'retries' | 'retryDelay'>
  onChange: (changed: Partial<Pick<RunPlan, 'retries' | 'retryDelay'>>) => void
}) {
  return (
    <FieldRow>
      <Field label="Try it again" hint="Times, from 0 to 10. A cancelled run is not tried again.">
        <Input
          type="number"
          min={0}
          max={10}
          value={retries}
          onChange={(event) => onChange({ retries: Number(event.target.value) })}
        />
      </Field>
      {retries > 0 && (
        <Field label="Wait before each try" hint="Seconds after the run failed.">
          <Input
            type="number"
            min={0}
            max={86400}
            value={retryDelay}
            onChange={(event) => onChange({ retryDelay: Number(event.target.value) })}
          />
        </Field>
      )}
    </FieldRow>
  )
}
