import { useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type {
  AfterTrigger,
  DbtRunRequest,
  IngestionRunRequest,
  Job,
  PythonRunRequest,
  ScheduleTrigger,
  TransformationRunRequest,
} from '@/api/client'
import { ingestionsQuery } from '@/features/ingestions/api'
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
import { slugify } from '@/lib/slug'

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
export function useJobForm(projectSlug: string, job?: Job) {
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(projectSlug))
  const { data: transformations } = useSuspenseQuery(transformationsQuery(projectSlug))
  const targets: TargetOption[] = [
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
    IngestionRunRequest & DbtRunRequest & PythonRunRequest
  >
  const transformationOf = (key: TargetKey | undefined) => {
    const parsed = key ? parseTargetKey(key) : undefined
    return parsed?.kind === 'transformation'
      ? transformations.find((t) => t.slug === parsed.slug)
      : undefined
  }

  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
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

  const slug = editedSlug ?? slugify(displayName)
  const picked = target ? parseTargetKey(target) : undefined
  const ingestion =
    picked?.kind === 'ingestion' ? ingestions.find((p) => p.slug === picked.slug) : undefined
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

  function runParameters(): IngestionRunRequest | TransformationRunRequest {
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
    buildValues,
  }
}

export type JobFormState = ReturnType<typeof useJobForm>

/** "a  b c" as ["a", "b", "c"]. */
function words(text: string): string[] {
  return text.split(/\s+/).filter(Boolean)
}
