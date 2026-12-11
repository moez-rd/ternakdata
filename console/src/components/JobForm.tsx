import { useSuspenseQuery } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import type {
  AfterTrigger,
  Job,
  IngestionRunRequest,
  ScheduleTrigger,
  TransformationRunRequest,
} from '@/api/client'
import { ingestionsQuery } from '@/api/ingestions'
import { transformationsQuery } from '@/api/transformations'
import {
  BROWSER_TIMEZONE,
  parseTargetKey,
  targetKey,
  targetKeyOf,
  TIMEZONES,
  type JobValues,
  type TargetKey,
} from '@/lib/jobs'
import { SLUG_PATTERN, slugify } from '@/lib/slug'
import { sourceNames } from '@/lib/tables'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Checkbox'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Notice } from '@/components/ui/Notice'
import { Select } from '@/components/ui/Select'

type TriggerDraft =
  | { kind: 'schedule'; cron: string; timezone: string }
  | { kind: 'after'; target: TargetKey }

type Command = TransformationRunRequest['command']

/**
 * A job's settings, to create one or change one. A job's slug and target never change, so
 * with `job` the form leaves them out; its display name has a form of its own.
 */
export function JobForm({
  projectSlug,
  job,
  pending,
  error,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  projectSlug: string
  job?: Job
  pending: boolean
  error: unknown
  submitLabel: string
  onSubmit: (values: JobValues) => void
  onCancel?: () => void
}) {
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(projectSlug))
  const { data: transformations } = useSuspenseQuery(transformationsQuery(projectSlug))
  const targets: { key: TargetKey; label: string }[] = [
    ...ingestions.map((p) => ({
      key: targetKey('ingestion', p.slug),
      label: `Ingestion ${p.display_name} (${p.slug})`,
    })),
    ...transformations.map((t) => ({
      key: targetKey('transformation', t.slug),
      label: `Transformation ${t.display_name} (${t.slug})`,
    })),
  ]
  const initialTarget: TargetKey | undefined = job ? targetKeyOf(job.target) : targets[0]?.key
  const parameters = (job?.parameters ?? {}) as Partial<
    IngestionRunRequest & TransformationRunRequest
  >

  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [target, setTarget] = useState<TargetKey | undefined>(initialTarget)
  // An ingestion's tables to copy; null: all of them, as the ingestion has them at each run.
  const [tables, setTables] = useState<string[] | null>(parameters.tables ?? null)
  const [command, setCommand] = useState<Command>(parameters.command ?? 'build')
  const [select, setSelect] = useState((parameters.select ?? []).join(' '))
  const [exclude, setExclude] = useState((parameters.exclude ?? []).join(' '))
  const [fullRefresh, setFullRefresh] = useState(parameters.full_refresh ?? false)
  const [retries, setRetries] = useState(job?.retries ?? 0)
  const [retryDelay, setRetryDelay] = useState(job?.retry_delay_seconds ?? 60)
  const [enabled, setEnabled] = useState(job?.enabled ?? true)
  const [triggers, setTriggers] = useState<TriggerDraft[]>(
    job
      ? job.triggers.map((t) =>
          t.kind === 'schedule'
            ? { kind: 'schedule', cron: t.cron ?? '', timezone: t.timezone ?? 'UTC' }
            : {
                kind: 'after',
                target: t.target ? targetKeyOf(t.target) : (targets[0]?.key ?? ('ingestion:' as TargetKey)),
              },
        )
      : [{ kind: 'schedule', cron: '0 2 * * *', timezone: BROWSER_TIMEZONE }],
  )
  const timezoneList = useId()
  const slug = editedSlug ?? slugify(displayName)
  const picked = target ? parseTargetKey(target) : undefined
  const ingestion =
    picked?.kind === 'ingestion' ? ingestions.find((p) => p.slug === picked.slug) : undefined
  const allTables = ingestion ? sourceNames(ingestion.source) : []

  if (!target || !picked) {
    return (
      <Notice>
        A job runs an ingestion or a transformation. Create one of those first.
      </Notice>
    )
  }

  function changeTarget(key: TargetKey) {
    setTarget(key)
    // Parameters belong to one target: start again from what Run now does.
    setTables(null)
    setCommand('build')
    setSelect('')
    setExclude('')
    setFullRefresh(false)
  }

  function runParameters(): IngestionRunRequest | TransformationRunRequest {
    if (picked?.kind === 'ingestion') {
      return { tables, full_refresh: fullRefresh }
    }
    return {
      command,
      select: words(select),
      exclude: words(exclude),
      full_refresh: command !== 'test' && fullRefresh,
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSubmit({
      display_name: displayName,
      slug,
      target: target as TargetKey,
      parameters: runParameters(),
      retries,
      retry_delay_seconds: retryDelay,
      enabled,
      triggers: triggers.map((trigger): ScheduleTrigger | AfterTrigger => {
        if (trigger.kind === 'schedule') {
          return trigger
        }
        return { kind: 'after', target: parseTargetKey(trigger.target) }
      }),
    })
  }

  function changeTrigger(index: number, trigger: TriggerDraft) {
    setTriggers(triggers.map((other, i) => (i === index ? trigger : other)))
  }

  return (
    <form onSubmit={submit}>
      {!job && (
        <>
          <label>
            Display name
            <input
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </label>
          <label>
            Slug
            <input
              required
              pattern={SLUG_PATTERN}
              value={slug}
              onChange={(event) => setEditedSlug(event.target.value)}
            />
            <small className="text-muted">
              3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot
              be changed later.
            </small>
          </label>
          <label>
            Runs
            <Select
              value={target}
              onValueChange={changeTarget}
              options={targets.map((t) => ({ value: t.key, label: t.label }))}
            />
            <small className="text-muted">It cannot be changed later.</small>
          </label>
        </>
      )}

      <h3>Each run</h3>
      {picked.kind === 'ingestion' ? (
        <>
          <fieldset>
            <Checkbox
              checked={tables === null}
              onCheckedChange={(checked) => setTables(checked ? null : allTables)}
            >
              All the ingestion&apos;s tables, as it has them at each run
            </Checkbox>
            {tables !== null &&
              allTables.map((name) => (
                <Checkbox
                  key={name}
                  checked={tables.includes(name)}
                  onCheckedChange={(checked) =>
                    setTables(
                      checked
                        ? allTables.filter((n) => n === name || tables.includes(n))
                        : tables.filter((n) => n !== name),
                    )
                  }
                >
                  <code>{name}</code>
                </Checkbox>
              ))}
          </fieldset>
          <Checkbox checked={fullRefresh} onCheckedChange={setFullRefresh}>
            Full refresh every run: empty the tables and copy every row again
          </Checkbox>
        </>
      ) : (
        <>
          <label>
            dbt command
            <Select
              value={command}
              onValueChange={setCommand}
              options={[
                { value: 'build', label: 'build: models, tests, seeds and snapshots' },
                { value: 'run', label: 'run: models only' },
                { value: 'test', label: 'test: tests only' },
              ]}
            />
          </label>
          <label>
            Select
            <input
              value={select}
              placeholder="all nodes"
              onChange={(event) => setSelect(event.target.value)}
            />
            <small className="text-muted">
              dbt <code>--select</code>, separated by spaces: <code>fct_sales+</code>,{' '}
              <code>tag:daily</code>, <code>path:models/mart</code>
            </small>
          </label>
          <label>
            Exclude
            <input
              value={exclude}
              placeholder="nothing"
              onChange={(event) => setExclude(event.target.value)}
            />
          </label>
          <Checkbox
            checked={command !== 'test' && fullRefresh}
            disabled={command === 'test'}
            onCheckedChange={setFullRefresh}
          >
            Full refresh every run: rebuild incremental models from scratch
          </Checkbox>
        </>
      )}

      <h3>When it runs</h3>
      {triggers.length === 0 && (
        <p className="text-muted">No triggers: the job runs only when someone starts it.</p>
      )}
      <datalist id={timezoneList}>
        {TIMEZONES.map((zone) => (
          <option key={zone} value={zone} />
        ))}
      </datalist>
      {triggers.map((trigger, index) => (
        <fieldset key={index} className="flex flex-wrap items-end gap-3 [&_label]:mb-0">
          {trigger.kind === 'schedule' ? (
            <>
              <label className="m-0 flex-row items-center gap-2">
                On the schedule
                <input
                  required
                  maxLength={100}
                  value={trigger.cron}
                  onChange={(event) =>
                    changeTrigger(index, { ...trigger, cron: event.target.value })
                  }
                />
              </label>
              <label className="m-0 flex-row items-center gap-2">
                in
                <input
                  required
                  list={timezoneList}
                  value={trigger.timezone}
                  onChange={(event) =>
                    changeTrigger(index, { ...trigger, timezone: event.target.value })
                  }
                />
              </label>
            </>
          ) : (
            <label className="m-0 flex-row items-center gap-2">
              After a successful run of
              <Select
                value={trigger.target}
                onValueChange={(next) => changeTrigger(index, { kind: 'after', target: next })}
                options={targets.map((t) => ({ value: t.key, label: t.label }))}
              />
            </label>
          )}
          <Button
            type="button"
            variant="quiet"
            onClick={() => setTriggers(triggers.filter((_, i) => i !== index))}
          >
            Remove
          </Button>
        </fieldset>
      ))}
      <p className="text-muted">
        A schedule is minute, hour, day of month, month and day of week:{' '}
        <code>0 2 * * *</code> is 02:00 every day, <code>*/15 * * * *</code> every quarter
        hour, <code>30 6 * * MON-FRI</code> 06:30 on weekdays. Or <code>@hourly</code>,{' '}
        <code>@daily</code>, <code>@weekly</code>, <code>@monthly</code>. A time missed while
        the orchestrator was down is skipped.
      </p>
      <div className="mb-2 flex items-center gap-4">
        <Button
          type="button"
          variant="quiet"
          onClick={() =>
            setTriggers([
              ...triggers,
              { kind: 'schedule', cron: '0 2 * * *', timezone: BROWSER_TIMEZONE },
            ])
          }
        >
          Add a schedule
        </Button>
        <Button
          type="button"
          variant="quiet"
          onClick={() =>
            setTriggers([
              ...triggers,
              { kind: 'after', target: targets.find((t) => t.key !== target)?.key ?? target },
            ])
          }
        >
          Add a run after another
        </Button>
      </div>

      <h3>When a run fails</h3>
      <label>
        Try it again
        <input
          type="number"
          min={0}
          max={10}
          value={retries}
          onChange={(event) => setRetries(Number(event.target.value))}
        />
        <small className="text-muted">Times, from 0 to 10. A cancelled run is not tried again.</small>
      </label>
      {retries > 0 && (
        <label>
          Wait before each try
          <input
            type="number"
            min={0}
            max={86400}
            value={retryDelay}
            onChange={(event) => setRetryDelay(Number(event.target.value))}
          />
          <small className="text-muted">Seconds after the run failed.</small>
        </label>
      )}
      <Checkbox checked={enabled} onCheckedChange={setEnabled}>
        Enabled: its triggers fire and its failed runs are tried again
      </Checkbox>

      <ErrorMessage error={error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={pending || (tables !== null && tables.length === 0)}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="quiet" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}

/** "a  b c" as ["a", "b", "c"]. */
function words(text: string): string[] {
  return text.split(/\s+/).filter(Boolean)
}
