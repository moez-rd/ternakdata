import type { Job } from '@/api/client'
import { canPublish } from '../versions/permissions'

/** What the job's page offers to the caller, beside Run, which every member has. */
export interface JobActions {
  /** Publish the file's folder as the next version. */
  publish: boolean
  /** Run once with other values for the parameters. */
  runWithValues: boolean
  /** Change, enable, disable and delete the job. */
  manage: boolean
}

/** Whether the job runs a Python file or notebook from a workspace, which has versions. */
export function hasVersions({ script }: Pick<Job, 'script'>): boolean {
  return script?.code.kind === 'workspace'
}

/** What the caller may do with the job. Only hides what the API would refuse; the API decides. */
export function jobActions(
  job: Pick<Job, 'script' | 'parameters'>,
  isOwner: boolean,
): JobActions {
  const { script, parameters } = job
  return {
    publish: script !== null && hasVersions(job) && canPublish('jobs', script, isOwner),
    runWithValues:
      script !== null && script.use_permission && Array.isArray(parameters) && parameters.length > 0,
    manage: isOwner,
  }
}
