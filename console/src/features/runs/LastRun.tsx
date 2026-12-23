import { Link } from '@tanstack/react-router'
import type { Run } from '@/api/client'
import { StatusBadge } from '@/components/StatusBadge'
import { Property } from '@/components/ui/Properties'
import { runDuration } from '@/features/runs/runs'
import { formatDateTime, formatRelativeTime } from '@/lib/format'

/** How the latest run of a target or a job went, among the `Properties` of a side bar. */
export function LastRun({ project, run }: { project: string; run: Run | undefined }) {
  const took = run && runDuration(run)
  return (
    <Property label="Last run" note={took && `Took ${took}`}>
      {run ? (
        <span className="flex flex-wrap items-center gap-2">
          <StatusBadge status={run.status} />
          <Link
            to="/p/$project/runs/$run"
            params={{ project, run: run.id }}
            title={formatDateTime(run.created_at)}
          >
            {formatRelativeTime(run.created_at)}
          </Link>
        </span>
      ) : (
        'Not run yet'
      )}
    </Property>
  )
}
