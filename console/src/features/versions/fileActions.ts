import type { Ingestion, Job, Transformation, Workspace } from '@/api/client'
import { isRunnable } from '../jobs/jobs'
import { canPublish } from './permissions'
import { targetsForWorkspaceFile, type PublishedTarget } from './publishedTarget'

/** What the workspace editor offers for the open file. */
export interface FileActions {
  /** The targets that run the file. Every member may run them. */
  targets: PublishedTarget[]
  /** Those of them the caller may publish. */
  publishable: PublishedTarget[]
  /** Create a job that runs the file. */
  createJob: boolean
}

/**
 * What the caller may do with a file of the workspace. Only hides what the API would refuse; the
 * API decides. The lists of targets are undefined until they are read.
 */
export function fileActions({
  project,
  workspace,
  path,
  transformations,
  ingestions,
  jobs,
  isOwner,
}: {
  project: string
  workspace: Pick<Workspace, 'id' | 'private'>
  path: string
  transformations: readonly Transformation[] | undefined
  ingestions: readonly Ingestion[] | undefined
  jobs: readonly Job[] | undefined
  isOwner: boolean
}): FileActions {
  // Runs and versions come from shared workspaces only.
  if (workspace.private) {
    return { targets: [], publishable: [], createJob: false }
  }
  const targets = targetsForWorkspaceFile(
    project,
    workspace.id,
    path,
    transformations ?? [],
    ingestions ?? [],
    jobs ?? [],
  )
  const isRead = Boolean(transformations && ingestions && jobs)
  return {
    targets,
    publishable: targets.filter(({ owner, access }) => canPublish(owner.family, access, isOwner)),
    createJob: isOwner && isRead && targets.length === 0 && isRunnable(path),
  }
}
