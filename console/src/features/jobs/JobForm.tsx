import { useId } from 'react'
import { FormSection } from '@/components/templates/FormPage'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Checkbox'
import { Select } from '@/components/ui/Select'
import { BROWSER_TIMEZONE, TIMEZONES } from '@/features/jobs/jobs'
import type { Command, JobFormState } from '@/features/jobs/useJobForm'
import { ParameterFields } from '@/features/transformations/ParameterFields'
import { parametersOf } from '@/features/transformations/parameters'
import { SLUG_PATTERN } from '@/lib/slug'

/**
 * The FormSection cards for creating or editing a job. A job's slug and target never change,
 * so in edit mode the General section is omitted; its display name has a form of its own.
 */
export function JobFormSections({ form }: { form: JobFormState }) {
  const timezoneList = useId()
  const {
    isEditing,
    targets,
    target,
    picked,
    allTables,
    transformation,
    values,
    setValues,
    displayName,
    setDisplayName,
    slug,
    setEditedSlug,
    changeTarget,
    tables,
    setTables,
    command,
    setCommand,
    select,
    setSelect,
    exclude,
    setExclude,
    fullRefresh,
    setFullRefresh,
    retries,
    setRetries,
    retryDelay,
    setRetryDelay,
    enabled,
    setEnabled,
    triggers,
    setTriggers,
    changeTrigger,
  } = form

  if (!target || !picked) {
    return null
  }

  return (
    <>
      {!isEditing && (
        <FormSection title="General">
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
              3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be
              changed later.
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
        </FormSection>
      )}

      <FormSection title="Each run">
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
        ) : transformation && transformation.kind !== 'dbt' ? (
          parametersOf(transformation).length > 0 ? (
            <ParameterFields
              parameters={parametersOf(transformation)}
              values={values}
              onChange={setValues}
            />
          ) : (
            <p className="text-muted">It has no parameters: each run runs it as it is.</p>
          )
        ) : (
          <>
            <label>
              dbt command
              <Select
                value={command}
                onValueChange={(next) => setCommand(next as Command)}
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
      </FormSection>

      <FormSection title="When it runs">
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
          A schedule is minute, hour, day of month, month and day of week: <code>0 2 * * *</code>{' '}
          is 02:00 every day, <code>*/15 * * * *</code> every quarter hour,{' '}
          <code>30 6 * * MON-FRI</code> 06:30 on weekdays. Or <code>@hourly</code>,{' '}
          <code>@daily</code>, <code>@weekly</code>, <code>@monthly</code>. A time missed while the
          orchestrator was down is skipped.
        </p>
        <div className="flex flex-wrap items-center gap-3">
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
      </FormSection>

      <FormSection title="When a run fails">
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
      </FormSection>
    </>
  )
}
