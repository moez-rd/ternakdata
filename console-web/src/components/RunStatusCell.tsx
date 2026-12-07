import type { Run } from '../api/client'
import { isActive } from '../api/runs'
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
    <span className="nowrap">
      <StatusBadge status={run.status} />
      {isActive(run) &&
        (run.cancel_requested_at ? (
          <span className="muted"> stopping…</span>
        ) : (
          <>
            {' '}
            <button
              type="button"
              className="button-link"
              disabled={cancelling}
              onClick={() => onCancel(run.id)}
            >
              Cancel
            </button>
          </>
        ))}
    </span>
  )
}
