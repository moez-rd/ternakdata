import { useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type {
  AfterTrigger,
  DbtRunRequest,
  IngestionRunRequest,
  Job,
  PythonRunRequest,
  ScheduleTrigger,
} from '@/api/client'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery } from '@/features/jobs/api'
import {
  BROWSER_TIMEZONE,
  parseTargetKey,
  targetKey,
  targetKeyOf,
  type JobValues,
  type TargetKey,
} from '@/features/jobs/jobs'
import { transformationsQuery } from '@/features/transformations/api'
import {
  initialValues,
  parametersOf,
  type ParameterValues,
} from '@/features/transformations/parameters'

export type TriggerDraft =
  | { kind: 'schedule'; cron: string; timezone: string }
  | { kind: 'after'; target: TargetKey }

export type Command = DbtRunRequest['command']

export interface TargetOption {
  key: TargetKey
  label: string
}

/**
 * Shared state and builders for creating or editing a job, used by both `FormPage` (new job)
 * and the job Settings tab.
 */
export function useJobForm(projectId: string, job?: Job) {
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(projectId))
  const { data: transformations } = useSuspenseQuery(transformationsQuery(projectId))
  const { data: jobs } = useSuspenseQuery(jobsQuery(projectId))
  const targets: TargetOption[] = [
    ...ingestions.map((p) => ({
      key: targetKey('ingestion', p.id),
      label: `Ingestion ${p.display_name}`,
    })),
    ...transformations.map((t) => ({
      key: targetKey('transformation', t.id),
      label: `Transformation ${t.display_name}`,
    })),
  ]
  // A job may also start after another job's script.
  const upstreams: TargetOption[] = [
    ...targets,
    ...jobs
      .filter((other) => other.script && other.id !== job?.id)
      .map((other) => ({
        key: targetKeyOf(other.target),
        label: `Job ${other.display_name}`,
      })),
  ]
  const initialTarget: TargetKey | undefined = job ? targetKeyOf(job.target) : targets[0]?.key
  const parameters = (job?.parameters ?? {}) as Partial<
    IngestionRunRequest & DbtRunRequest & PythonRunRequest
  >
  const transformationOf = (key: TargetKey | undefined) => {
    const parsed = key ? parseTargetKey(key) : undefined
    return parsed?.kind === 'transformation'
      ? transformations.find((t) => t.id === parsed.id)
      : undefined
  }

  const [displayName, setDisplayName] = useState('')
  const [target, setTarget] = useState<TargetKey | undefined>(initialTarget)
  // An ingestion's tables to copy; null: all of them, as the ingestion has them at each run.
  const [tables, setTables] = useState<string[] | null>(parameters.tables ?? null)
  const [command, setCommand] = useState<Command>(parameters.command ?? 'build')
  const [select, setSelect] = useState((parameters.select ?? []).join(' '))
  const [exclude, setExclude] = useState((parameters.exclude ?? []).join(' '))
  const [fullRefresh, setFullRefresh] = useState(parameters.full_refresh ?? false)
  // A Python transformation's parameter values.
  const [values, setValues] = useState<ParameterValues>(() => {
    const transformation = transformationOf(initialTarget)
    return transformation ? initialValues(parametersOf(transformation), parameters.parameters) : {}
  })
  const [retries, setRetries] = useState(job?.retries ?? 0)
  const [retryDelay, setRetryDelay] = useState(job?.retry_delay_seconds ?? 60)
  const [enabled, setEnabled] = useState(job?.enabled ?? true)
  const [syncedEnabled, setSyncedEnabled] = useState(job?.enabled)
  if (job && job.enabled !== syncedEnabled) {
    setSyncedEnabled(job.enabled)
    setEnabled(job.enabled)
  }
  const [triggers, setTriggers] = useState<TriggerDraft[]>(
    job
      ? job.triggers.map((t) =>
          t.kind === 'schedule'
            ? { kind: 'schedule', cron: t.cron ?? '', timezone: t.timezone ?? 'UTC' }
            : {
                kind: 'after',
                target: t.target
                  ? targetKeyOf(t.target)
                  : (targets[0]?.key ?? ('ingestion:' as TargetKey)),
              },
        )
      : [{ kind: 'schedule', cron: '0 2 * * *', timezone: BROWSER_TIMEZONE }],
  )

  const picked = target ? parseTargetKey(target) : undefined
  const ingestion =
    picked?.kind === 'ingestion' ? ingestions.find((p) => p.id === picked.id) : undefined
  const allTables = ingestion?.tables ?? []
  const transformation = transformationOf(target)
  const hasTargets = Boolean(target && picked)
  const submitDisabled = tables !== null && tables.length === 0

  function changeTarget(key: TargetKey) {
    setTarget(key)
    // Parameters belong to one target: start again from what Run does.
    setTables(null)
    setCommand('build')
    setSelect('')
    setExclude('')
    setFullRefresh(false)
    const next = transformationOf(key)
    setValues(next ? initialValues(parametersOf(next)) : {})
  }

  function runParameters(): JobValues['parameters'] {
    if (picked?.kind === 'script') {
      return undefined
    }
    if (picked?.kind === 'ingestion') {
      return { tables, full_refresh: fullRefresh }
    }
    if (transformation && transformation.kind !== 'dbt') {
      return { parameters: values }
    }
    return {
      command,
      select: words(select),
      exclude: words(exclude),
      full_refresh: command !== 'test' && fullRefresh,
    }
  }

  function buildValues(): JobValues {
    return {
      display_name: displayName,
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
    }
  }

  function changeTrigger(index: number, trigger: TriggerDraft) {
    setTriggers(triggers.map((other, i) => (i === index ? trigger : other)))
  }

  return {
    isEditing: Boolean(job),
    hasTargets,
    submitDisabled,
    targets,
    upstreams,
    target,
    picked,
    allTables,
    transformation,
    values,
    setValues,
    displayName,
    setDisplayName,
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
    buildValues,
  }
}

export type JobFormState = ReturnType<typeof useJobForm>

/** "a  b c" as ["a", "b", "c"]. */
function words(text: string): string[] {
  return text.split(/\s+/).filter(Boolean)
}
