import type {
  AfterTrigger,
  Job,
  JobCreate,
  JobTrigger,
  JobUpdate,
  PipelineRunRequest,
  ScheduleTrigger,
  TransformationRunRequest,
} from '../api/client'

/** A target as a form picks it: "pipeline:shop" or "transformation:shop". */
export type TargetKey = `${'pipeline' | 'transformation'}:${string}`

export function targetKey(kind: 'pipeline' | 'transformation', slug: string): TargetKey {
  return `${kind}:${slug}`
}

export function parseTargetKey(key: TargetKey): {
  kind: 'pipeline' | 'transformation'
  slug: string
} {
  const [kind, slug] = key.split(':') as ['pipeline' | 'transformation', string]
  return { kind, slug }
}

/** The time zone the browser is in: where a new schedule is most likely meant. */
export const BROWSER_TIMEZONE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

/** The time zones a schedule may name, for suggestions. */
export const TIMEZONES = ['UTC', ...Intl.supportedValuesOf('timeZone').filter((z) => z !== 'UTC')]

/** "0 2 * * * in Asia/Jakarta", "after pipeline shop". */
export function describeTrigger(trigger: JobTrigger): string {
  if (trigger.kind === 'schedule') {
    return `${trigger.cron} in ${trigger.timezone}`
  }
  return trigger.pipeline
    ? `after pipeline ${trigger.pipeline}`
    : `after transformation ${trigger.transformation}`
}

/** The soonest a schedule of the job fires, if it has one and is enabled. */
export function nextRunAt(job: Job): string | null {
  const times = job.triggers.flatMap((trigger) => (trigger.next_run_at ? [trigger.next_run_at] : []))
  return times.length > 0 ? times.reduce((a, b) => (a < b ? a : b)) : null
}

/** "2 times, 60 s apart", or "never". */
export function describeRetries(job: Job): string {
  if (job.retries === 0) {
    return 'never'
  }
  const times = job.retries === 1 ? 'once' : `${job.retries} times`
  return `${times}, ${job.retry_delay_seconds} s after the failure`
}

/** What JobForm gives: a job's settings, the target as a TargetKey. */
export type JobValues = {
  display_name: string
  slug: string
  target: TargetKey
  parameters: PipelineRunRequest | TransformationRunRequest
  retries: number
  retry_delay_seconds: number
  enabled: boolean
  triggers: (ScheduleTrigger | AfterTrigger)[]
}

export function toJobCreate(values: JobValues): JobCreate {
  const { kind, slug } = parseTargetKey(values.target)
  return {
    slug: values.slug,
    display_name: values.display_name,
    pipeline: kind === 'pipeline' ? slug : null,
    transformation: kind === 'transformation' ? slug : null,
    parameters: values.parameters,
    retries: values.retries,
    retry_delay_seconds: values.retry_delay_seconds,
    enabled: values.enabled,
    triggers: values.triggers,
  }
}

/** All but the slug, the display name and the target, which this form does not change. */
export function toJobUpdate(values: JobValues): JobUpdate {
  return {
    parameters: values.parameters,
    retries: values.retries,
    retry_delay_seconds: values.retry_delay_seconds,
    enabled: values.enabled,
    triggers: values.triggers,
  }
}
