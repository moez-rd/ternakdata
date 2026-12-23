import type { Catalog, Ingestion, Job, Run, Transformation, VersionChanges } from '@/api/client'
import { hasVersionChanges, type VersionOwner } from '../versions/publishedTarget'

/** Something of the project a person should look at: what it is, why, and how bad. */
export interface AttentionItem {
  kind: 'catalog' | Run['target']['kind']
  /** Where it is: its id, or for a catalog its name in SQL. */
  id: string
  name: string
  reason: string
  status: 'failed' | 'unpublished'
}

type PublishChanges = Parameters<typeof hasVersionChanges>[0] & Pick<VersionChanges, 'version'>

/** A target whose code is published from a workspace, and what publishing it now would
 * change; null until that is known. */
export interface WorkspaceTarget {
  owner: VersionOwner
  name: string
  changes: PublishChanges | null
}

/** The project's targets whose runs run a published version of workspace code. */
export function workspaceOwners(
  project: string,
  transformations: readonly Transformation[],
  ingestions: readonly Ingestion[],
  jobs: readonly Job[],
): Pick<WorkspaceTarget, 'owner' | 'name'>[] {
  return [
    ...ingestions
      .filter((ingestion) => ingestion.source.kind === 'python')
      .map(({ id, display_name }) => ({
        owner: { project, family: 'ingestions' as const, id },
        name: display_name,
      })),
    ...transformations
      .filter((transformation) => transformation.code.kind === 'workspace')
      .map(({ id, display_name }) => ({
        owner: { project, family: 'transformations' as const, id },
        name: display_name,
      })),
    ...jobs
      .filter((job) => job.script?.code.kind === 'workspace')
      .map(({ id, display_name }) => ({
        owner: { project, family: 'jobs' as const, id },
        name: display_name,
      })),
  ]
}

/** Targets whose latest ended run failed, with how many failed in a row. `runs` are the latest
 * first; those still going on, and cancelled ones, say nothing about the target. */
function failingTargets(runs: readonly Run[]): AttentionItem[] {
  const targets = new Map<string, { target: Run['target']; failures: number; succeeded: boolean }>()
  for (const run of runs) {
    if (run.status !== 'failed' && run.status !== 'succeeded') {
      continue
    }
    const key = `${run.target.kind}/${run.target.id}`
    const seen = targets.get(key) ?? { target: run.target, failures: 0, succeeded: false }
    targets.set(key, seen)
    if (run.status === 'succeeded') {
      seen.succeeded = true
    } else if (!seen.succeeded) {
      seen.failures += 1
    }
  }
  return [...targets.values()]
    .filter(({ failures }) => failures > 0)
    .map(({ target, failures }) => ({
      kind: target.kind,
      id: target.id,
      name: target.display_name,
      reason: failures === 1 ? 'The last run failed' : `Failed ${failures} times in a row`,
      status: 'failed',
    }))
}

const FAMILY_KIND = {
  ingestions: 'ingestion',
  transformations: 'transformation',
  jobs: 'script',
} as const

function codeItem({ owner, name, changes }: WorkspaceTarget): AttentionItem[] {
  if (!changes) {
    return []
  }
  const item = {
    kind: FAMILY_KIND[owner.family],
    id: owner.id,
    name,
  }
  if (changes.version === null) {
    return [{ ...item, reason: 'No published version, so it cannot run', status: 'unpublished' }]
  }
  if (changes.environment_failed) {
    const reason = `Packages of version ${changes.version} failed to install`
    return [{ ...item, reason, status: 'failed' }]
  }
  return hasVersionChanges(changes)
    ? [{ ...item, reason: `Code changed since version ${changes.version}`, status: 'unpublished' }]
    : []
}

/** What needs attention in a project, failures first. */
export function attentionItems({
  catalogs,
  runs,
  targets,
}: {
  catalogs: readonly Pick<Catalog, 'sql_name' | 'display_name' | 'status'>[]
  runs: readonly Run[]
  targets: readonly WorkspaceTarget[]
}): AttentionItem[] {
  const items: AttentionItem[] = [
    ...catalogs
      .filter((catalog) => catalog.status === 'failed')
      .map(({ sql_name, display_name }) => ({
        kind: 'catalog' as const,
        id: sql_name,
        name: display_name,
        reason: 'The catalog is not ready',
        status: 'failed' as const,
      })),
    ...failingTargets(runs),
    ...targets.flatMap(codeItem),
  ]
  return [
    ...items.filter((item) => item.status === 'failed'),
    ...items.filter((item) => item.status !== 'failed'),
  ]
}
