import type { CatalogStatus, NodeResult, ProjectStatus, RunStatus } from '../api/client'

export function StatusBadge({
  status,
}: {
  status: ProjectStatus | CatalogStatus | RunStatus | NodeResult['status']
}) {
  return <span className={`badge badge-${status}`}>{status}</span>
}
