import type { Job, JobTrigger, TargetKind, TargetRef } from '@/api/client'
import type { IconName } from '@/components/Icon'
import { describeParameters } from '../runs/runs'
import { baseName } from '../workspaces/workspacePaths'

/** What people call a target of this kind: a script is its job to them. */
export function targetNoun(kind: TargetKind): string {
  return kind === 'script' ? 'job' : kind
}

/** Whether a job can run this file: a Python file or a notebook. */
export function isRunnable(path: string): boolean {
  return /\.(py|ipynb)$/.test(path)
}

/** What people call such a file; "File" while none is named. */
export function fileKind(path: string): 'Python file' | 'Notebook' | 'File' {
  return path.endsWith('.ipynb') ? 'Notebook' : path.endsWith('.py') ? 'Python file' : 'File'
}

/** What a job runs, as people read it: "Notebook daily_report.ipynb", "Ingestion Shop orders". */
export function whatRuns({ script, target }: Pick<Job, 'script' | 'target'>): {
  icon: IconName
  kind: string
  name: string
} {
  if (script) {
    const { main } = script.code
    const icon = main.endsWith('.ipynb') ? 'notebook' : 'file-py'
    return { icon, kind: fileKind(main), name: baseName(main) }
  }
  return target.kind === 'ingestion'
    ? { icon: 'ingestions', kind: 'Ingestion', name: target.display_name }
    : { icon: 'transformations', kind: 'Transformation', name: target.display_name }
}

/** What each run of a job with an ingestion or a transformation does: "All its tables", "dbt build". */
export function eachRunText({ target, parameters }: Pick<Job, 'target' | 'parameters'>): string {
  const does = describeParameters(parameters)
  if (target.kind !== 'ingestion' || ('tables' in parameters && parameters.tables)) {
    return does || 'Its code as it is'
  }
  return does ? `All its tables · ${does}` : 'All its tables'
}

/** The jobs that run after this one, as only its own file can be run after. It cannot be deleted
 * while there are any. */
export function jobsAfter({ id, script }: Pick<Job, 'id' | 'script'>, jobs: readonly Job[]): Job[] {
  return script
    ? jobs.filter(
        (other) =>
          other.id !== id &&
          other.triggers.some(({ target }) => target?.kind === 'script' && target.id === id),
      )
    : []
}

/** A target as a form picks it, such as "ingestion:<id>". */
export type TargetKey = `${TargetKind}:${string}`

export function targetKey(kind: TargetKind, id: string): TargetKey {
  return `${kind}:${id}`
}

export function targetKeyOf(ref: TargetRef): TargetKey {
  return `${ref.kind}:${ref.id}`
}

export function parseTargetKey(key: TargetKey): TargetRef {
  const [kind, id] = key.split(':') as [TargetKind, string]
  return { kind, id }
}

/** The time zone the browser is in: where a new schedule is most likely meant. */
export const BROWSER_TIMEZONE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

/** The time zones a schedule may name, for suggestions. */
export const TIMEZONES = ['UTC', ...Intl.supportedValuesOf('timeZone').filter((z) => z !== 'UTC')]

/** "0 2 * * * in Asia/Jakarta", "after ingestion shop", "after job report". */
export function describeTrigger(trigger: JobTrigger): string {
  if (trigger.kind === 'schedule') {
    return `${trigger.cron} in ${trigger.timezone}`
  }
  return trigger.target
    ? `after ${targetNoun(trigger.target.kind)} ${trigger.target.display_name}`
    : 'after target'
}

/** The soonest a schedule of the job fires, if it has one and is enabled. */
export function nextRunAt(job: Job): string | null {
  const times = job.triggers.flatMap((trigger) => (trigger.next_run_at ? [trigger.next_run_at] : []))
  return times.length > 0 ? times.reduce((a, b) => (a < b ? a : b)) : null
}

/** "2 times, 60 s after the failure", or "Never". */
export function describeRetries(job: Job): string {
  if (job.retries === 0) {
    return 'Never'
  }
  const times = job.retries === 1 ? 'Once' : `${job.retries} times`
  return `${times}, ${job.retry_delay_seconds} s after the failure`
}
