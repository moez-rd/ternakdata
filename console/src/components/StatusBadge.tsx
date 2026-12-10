import type { CatalogStatus, NodeResult, ProjectStatus, RunStatus } from '../api/client'
import { badgeStyles, type BadgeTone } from '../lib/styles'

type Status = ProjectStatus | CatalogStatus | RunStatus | NodeResult['status']

const STATUS_TONE: Record<Status, BadgeTone> = {
  active: 'ok',
  succeeded: 'ok',
  success: 'ok',
  provisioning: 'warn',
  queued: 'warn',
  running: 'warn',
  warn: 'warn',
  failed: 'fail',
  error: 'fail',
  skipped: 'neutral',
  cancelled: 'neutral',
}

export function StatusBadge({ status }: { status: Status }) {
  return <span className={badgeStyles(STATUS_TONE[status])}>{status}</span>
}
