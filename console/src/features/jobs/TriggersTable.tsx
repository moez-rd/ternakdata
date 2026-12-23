import type { Job, JobTrigger } from '@/api/client'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { targetNoun } from '@/features/jobs/jobs'
import { TargetLink } from '@/features/runs/TargetLink'
import { formatDateTime } from '@/lib/format'

/** What starts a job, and when each does so next. */
export function TriggersTable({ project, job }: { project: string; job: Job }) {
  if (job.triggers.length === 0) {
    return <p className="m-0 text-muted">Only when someone starts it.</p>
  }
  return (
    <Table>
      <TableHead>
        <TableRow>
          <TableColumnHeader>Trigger</TableColumnHeader>
          <TableColumnHeader>Next</TableColumnHeader>
        </TableRow>
      </TableHead>
      <TableBody>
        {job.triggers.map((trigger, index) => (
          <TableRow key={index}>
            <TableRowHeader>
              <Trigger project={project} trigger={trigger} />
            </TableRowHeader>
            <TableCell>
              <Next trigger={trigger} enabled={job.enabled} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function Trigger({ project, trigger }: { project: string; trigger: JobTrigger }) {
  if (trigger.kind === 'schedule') {
    return (
      <>
        <span className="whitespace-nowrap">{trigger.cron}</span>{' '}
        <span className="font-normal text-muted">{trigger.timezone}</span>
      </>
    )
  }
  return trigger.target ? (
    <>
      After {targetNoun(trigger.target.kind)}{' '}
      <TargetLink project={project} target={trigger.target} />
    </>
  ) : (
    'After another run'
  )
}

function Next({ trigger, enabled }: { trigger: JobTrigger; enabled: boolean }) {
  if (enabled && trigger.next_run_at) {
    return <span className="tabular-nums">{formatDateTime(trigger.next_run_at)}</span>
  }
  return (
    <span className="text-muted">
      {!enabled
        ? 'The job is disabled'
        : trigger.kind === 'after'
          ? 'When that run succeeds'
          : 'Not worked out yet'}
    </span>
  )
}
