import type {
  AfterTrigger,
  Job,
  JobCreate,
  JobTrigger,
  JobUpdate,
  IngestionRunRequest,
  ScheduleTrigger,
  TargetKind,
  TargetRef,
  TransformationRunRequest,
} from '@/api/client'

/** A target as a form picks it: "ingestion:shop" or "transformation:shop". */
export type TargetKey = `${TargetKind}:${string}`

export function targetKey(kind: TargetKind, slug: string): TargetKey {
  return `${kind}:${slug}`
}

export function targetKeyOf(ref: TargetRef): TargetKey {
  return `${ref.kind}:${ref.slug}`
}

export function parseTargetKey(key: TargetKey): TargetRef {
  const [kind, slug] = key.split(':') as [TargetKind, string]
  return { kind, slug }
}

/** The time zone the browser is in: where a new schedule is most likely meant. */
export const BROWSER_TIMEZONE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

/** The time zones a schedule may name, for suggestions. */
export const TIMEZONES = ['UTC', ...Intl.supportedValuesOf('timeZone').filter((z) => z !== 'UTC')]

/** "0 2 * * * in Asia/Jakarta", "after ingestion shop". */
export function describeTrigger(trigger: JobTrigger): string {
  if (trigger.kind === 'schedule') {
    return `${trigger.cron} in ${trigger.timezone}`
  }
  return trigger.target ? `after ${trigger.target.kind} ${trigger.target.slug}` : 'after target'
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
  parameters: IngestionRunRequest | TransformationRunRequest
  retries: number
  retry_delay_seconds: number
  enabled: boolean
  triggers: (ScheduleTrigger | AfterTrigger)[]
}

export function toJobCreate(values: JobValues): JobCreate {
  return {
    slug: values.slug,
    display_name: values.display_name,
    target: parseTargetKey(values.target),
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
