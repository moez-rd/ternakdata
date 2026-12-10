import type { Run } from '../api/client'
import { isActive } from '../api/runs'
import { Button } from './Button'
import { StatusBadge } from './StatusBadge'

/** A run's status, and a way to cancel it while it is queued or running. */
export function RunStatusCell({
  run,
  onCancel,
  cancelling,
}: {
  run: Run
  onCancel: (runId: string) => void
  cancelling: boolean
}) {
  return (
    <span className="whitespace-nowrap">
      <StatusBadge status={run.status} />
      {isActive(run) &&
        (run.cancel_requested_at ? (
          <span className="text-muted"> stopping…</span>
        ) : (
          <>
            {' '}
            <Button
              type="button"
              variant="link"
              disabled={cancelling}
              onClick={() => onCancel(run.id)}
            >
              Cancel
            </Button>
          </>
        ))}
    </span>
  )
}
