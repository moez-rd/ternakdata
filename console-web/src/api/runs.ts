import type { Run } from './client'

const ACTIVE: Run['status'][] = ['queued', 'running']

/** Whether the run, of a pipeline or a transformation, is still queued or running. */
export function isActive(run: Run): boolean {
  return ACTIVE.includes(run.status)
}
