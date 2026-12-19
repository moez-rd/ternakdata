import type {
  CatalogStatus,
  EnvironmentStatus,
  NodeResult,
  ProjectStatus,
  RunStatus,
} from '@/api/client'
import { Badge, type BadgeTone } from '@/components/ui/Badge'

type Status = ProjectStatus | CatalogStatus | RunStatus | NodeResult['status'] | EnvironmentStatus

const STATUS_TONE: Record<Status, BadgeTone> = {
  active: 'ok',
  succeeded: 'ok',
  success: 'ok',
  ready: 'ok',
  provisioning: 'info',
  running: 'info',
  building: 'info',
  queued: 'neutral',
  warn: 'warn',
  failed: 'fail',
  error: 'fail',
  skipped: 'neutral',
  cancelled: 'neutral',
}

export function StatusBadge({ status }: { status: Status }) {
  return (
    <Badge tone={STATUS_TONE[status]}>
      {/* A spinning ring marks the statuses that change while the page is open. */}
      {(status === 'running' || status === 'building') && (
        <span
          aria-hidden="true"
          className="size-2.5 rounded-full border-[1.5px] border-current border-t-transparent motion-safe:animate-spin"
        />
      )}
      {status}
    </Badge>
  )
}
