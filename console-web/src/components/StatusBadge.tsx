import type { CatalogStatus, ProjectStatus } from '../api/client'

export function StatusBadge({ status }: { status: ProjectStatus | CatalogStatus }) {
  return <span className={`badge badge-${status}`}>{status}</span>
}
