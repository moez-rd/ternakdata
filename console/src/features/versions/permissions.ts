import type { Ingestion, PythonParameter, Transformation } from '@/api/client'
import type { VersionOwner } from '@/features/versions/publishedTarget'
import { needsValues } from '../transformations/parameters'

// What the caller may do with a target. Only hides what the API would refuse; the API decides.

/** The account a target runs as, and whether the caller has use permission on it. */
export type TargetAccess = Pick<Transformation | Ingestion, 'run_as' | 'use_permission'>

type Family = VersionOwner['family']

/** Whether the caller may publish it. A Python ingestion's code gets its connection's secret, so
 * that is for owners. */
export function canPublish(family: Family, access: TargetAccess, canManage: boolean): boolean {
  return family === 'ingestions' ? canManage : access.use_permission
}

/** Who can publish it, to a caller who may not. */
export function publisherOf(family: Family, access: TargetAccess): string {
  return family === 'ingestions'
    ? 'a project owner'
    : `someone who may use service account ${access.run_as.name}`
}

/** Why the caller may not run it at all: it asks for values, which they may not give. */
export function runRefusal(
  access: TargetAccess,
  parameters: readonly PythonParameter[],
): string | undefined {
  if (access.use_permission || !needsValues([...parameters])) {
    return undefined
  }
  return `Its runs need parameter values, and only people who may use service account ${access.run_as.name} can give them. A project owner can let you use it.`
}
