import type { CatalogStatus, NodeResult, ProjectStatus, RunStatus } from '@/api/client'
import { Badge, type BadgeTone } from '@/components/ui/Badge'

type Status = ProjectStatus | CatalogStatus | RunStatus | NodeResult['status']

const STATUS_TONE: Record<Status, BadgeTone> = {
  active: 'ok',
  succeeded: 'ok',
  success: 'ok',
  provisioning: 'info',
  running: 'info',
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
      {/* A spinning ring marks the one status that changes while the page is open. */}
      {status === 'running' && (
        <span
          aria-hidden="true"
          className="size-2.5 rounded-full border-[1.5px] border-current border-t-transparent motion-safe:animate-spin"
        />
      )}
      {status}
    </Badge>
  )
}
