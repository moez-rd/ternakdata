import type { Ingestion, Transformation } from '@/api/client'
import type { VersionOwner } from '@/features/versions/publishedTarget'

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
