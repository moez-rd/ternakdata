import type { CatalogStatus, ProjectStatus, RunStatus } from '../api/client'

export function StatusBadge({ status }: { status: ProjectStatus | CatalogStatus | RunStatus }) {
  return <span className={`badge badge-${status}`}>{status}</span>
}
