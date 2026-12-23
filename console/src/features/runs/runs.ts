import type {
  FilesResultRead,
  IngestionResultRead,
  IngestionRunRequest,
  Run,
  RunCause,
  DbtRunRequest,
  PythonRunRequest,
  TransformationResultRead,
} from '@/api/client'
import { formatDuration } from '../../lib/format'

/** An ingestion run's result, once it succeeded. */
export function ingestionResult(run: Run): IngestionResultRead | null {
  return run.result && 'tables' in run.result ? run.result : null
}

/** The result of an ingestion's run into a volume, failed or not: its files' counts. */
export function filesResult(run: Run): FilesResultRead | null {
  return run.result && 'files' in run.result ? run.result : null
}

/** "3 copied, 10 up to date, 1 failed": how a run's files went, all items together. */
export function filesSummary(run: Run): string {
  const items = filesResult(run)?.files
  if (!items) {
    return ''
  }
  const total = (key: 'copied' | 'skipped' | 'failed') =>
    items.reduce((sum, item) => sum + item[key], 0)
  const words = [`${total('copied').toLocaleString()} copied`]
  words.push(`${total('skipped').toLocaleString()} up to date`)
  if (total('failed') > 0) {
    words.push(`${total('failed').toLocaleString()} failed`)
  }
  return words.join(', ')
}

/** A transformation run's result: its commit and nodes. */
export function transformationResult(run: Run): TransformationResultRead | null {
  return run.result && 'nodes' in run.result ? run.result : null
}

/** What a run, or each run of a job, does, in a few words: "orders, customers · full
 * refresh", "dbt run --select tag:daily", "day=2026-12-31, limit=10". Empty for a plain run
 * of a whole ingestion, or of Python code without parameters. */
export function describeParameters(parameters: Run['parameters']): string {
  if (Array.isArray(parameters)) {
    return parameters.map(({ name, value }) => `${name}=${String(value)}`).join(', ')
  }
  if ('parameters' in parameters) {
    const values = (parameters as PythonRunRequest).parameters
    return Object.entries(values)
      .map(([name, value]) => `${name}=${String(value)}`)
      .join(', ')
  }
  if ('command' in parameters) {
    const request = parameters as DbtRunRequest
    const words = [`dbt ${request.command ?? 'build'}`]
    if (request.select?.length) {
      words.push(`--select ${request.select.join(' ')}`)
    }
    if (request.exclude?.length) {
      words.push(`--exclude ${request.exclude.join(' ')}`)
    }
    if (request.full_refresh) {
      words.push('--full-refresh')
    }
    return words.join(' ')
  }
  const request = parameters as IngestionRunRequest
  const words = []
  if (request.tables) {
    words.push(request.tables.join(', '))
  }
  if (request.full_refresh) {
    words.push('full refresh')
  }
  return words.join(' · ')
}

export const CAUSE_LABELS: Record<RunCause, string> = {
  manual: 'Run',
  schedule: 'Schedule',
  after: 'After another run',
  retry: 'Retry',
}

/** "12 succeeded, 1 failed, 3 skipped": how many nodes went how. */
export function nodeSummary(run: Run): string {
  const nodes = transformationResult(run)?.nodes
  if (!nodes || nodes.length === 0) {
    return ''
  }
  const counts = new Map<string, number>()
  for (const node of nodes) {
    counts.set(node.status, (counts.get(node.status) ?? 0) + 1)
  }
  const words = { success: 'succeeded', warn: 'warned', error: 'failed', skipped: 'skipped' }
  return Object.entries(words)
    .filter(([status]) => counts.has(status))
    .map(([status, word]) => `${counts.get(status)} ${word}`)
    .join(', ')
}

/** A run's short name: the end of its id, which differs between runs started close together
 * (the start of a UUIDv7 is its time). */
export function runName(run: Run): string {
  return run.id.slice(-8)
}

/** What a run was asked to do: "orders · full refresh", "dbt build", or all of an ingestion. */
export function runMode(run: Run): string {
  const does = describeParameters(run.parameters)
  if (does || run.target.kind !== 'ingestion') {
    return does || '-'
  }
  return filesResult(run) ? 'All files' : 'All tables'
}

/** How long the run took, or has taken so far; empty before it started. */
export function runDuration(run: Run, now: string = new Date().toISOString()): string {
  return run.started_at ? formatDuration(run.started_at, run.finished_at ?? now) : ''
}

/** How long the run took in seconds, for sorting; -1 before it started. */
export function runSeconds(run: Run): number {
  if (!run.started_at) {
    return -1
  }
  return (Date.parse(run.finished_at ?? new Date().toISOString()) - Date.parse(run.started_at)) / 1000
}
