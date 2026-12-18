import { Link, type LinkProps } from '@tanstack/react-router'
import type { Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon, type IconName } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { RunStartedBy, RunTarget } from '@/features/runs/RunLinks'
import { runDuration, runName } from '@/features/runs/runs'
import { formatDateTime } from '@/lib/format'

export interface OverviewCountValues {
  catalogs: number | undefined
  connections: number | undefined
  ingestions: number | undefined
  transformations: number | undefined
  jobs: number | undefined
  shares: number | undefined
}

const COUNT_CARDS: {
  key: keyof OverviewCountValues
  label: string
  icon: IconName
  to: NonNullable<LinkProps['to']>
}[] = [
  { key: 'catalogs', label: 'Catalogs', icon: 'catalog', to: '/p/$project/catalog' },
  { key: 'connections', label: 'Connections', icon: 'connections', to: '/p/$project/connections' },
  { key: 'ingestions', label: 'Ingestions', icon: 'ingestions', to: '/p/$project/ingestions' },
  {
    key: 'transformations',
    label: 'Transformations',
    icon: 'transformations',
    to: '/p/$project/transformations',
  },
  { key: 'jobs', label: 'Jobs', icon: 'jobs', to: '/p/$project/jobs' },
  { key: 'shares', label: 'Shares', icon: 'sharing', to: '/p/$project/sharing' },
]

/** Counts of the project's resources, each linking to its page. */
export function OverviewCounts({
  project,
  counts,
}: {
  project: string
  counts: OverviewCountValues
}) {
  return (
    <section aria-label="Resources" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {COUNT_CARDS.map((item) => {
        const value = counts[item.key]
        return (
          <Link
            key={item.key}
            to={item.to}
            params={{ project } as never}
            className="flex flex-col gap-2 rounded-lg border border-border bg-surface p-4 text-text no-underline transition-colors hover:border-accent hover:no-underline focus-visible:outline-2 focus-visible:outline-accent"
          >
            <span className="flex items-center gap-2 text-sm text-muted">
              <Icon name={item.icon} />
              {item.label}
            </span>
            <span className="text-2xl font-semibold tabular-nums">
              {value === undefined ? '…' : value.toLocaleString()}
            </span>
          </Link>
        )
      })}
    </section>
  )
}

/** The project's latest 10 runs of any target, linking each run to its page. */
export function LatestRuns({
  project,
  runs,
  isPending,
  error,
}: {
  project: string
  runs: Run[] | undefined
  isPending: boolean
  error: unknown
}) {
  const latest = runs?.slice(0, 10)

  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="m-0">Latest runs</h2>
        <Link to="/p/$project/runs" params={{ project }} className="text-sm">
          All runs
        </Link>
      </div>
      <ErrorMessage error={error} />
      {isPending && !latest ? (
        <p className="m-0 text-muted">Loading…</p>
      ) : latest && latest.length === 0 ? (
        <EmptyState title="No runs yet">
          Runs start from an ingestion, a transformation or a job.
        </EmptyState>
      ) : (
        latest && (
          <Table className="min-w-[44rem]">
            <TableHead>
              <TableRow>
                <TableColumnHeader>Run</TableColumnHeader>
                <TableColumnHeader>Target</TableColumnHeader>
                <TableColumnHeader>Status</TableColumnHeader>
                <TableColumnHeader>Started</TableColumnHeader>
                <TableColumnHeader>Duration</TableColumnHeader>
                <TableColumnHeader>Started by</TableColumnHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {latest.map((run) => (
                <TableRow key={run.id}>
                  <TableRowHeader className="tabular-nums">
                    <Link to="/p/$project/runs/$run" params={{ project, run: run.id }}>
                      {runName(run)}
                    </Link>
                  </TableRowHeader>
                  <TableCell>
                    <RunTarget project={project} run={run} />
                  </TableCell>
                  <TableCell>
                    <StatusBadge status={run.status} />
                  </TableCell>
                  <TableCell>
                    <span className="whitespace-nowrap tabular-nums">
                      {run.started_at ? formatDateTime(run.started_at) : <span className="text-muted">-</span>}
                    </span>
                  </TableCell>
                  <TableCell>
                    <span className="whitespace-nowrap tabular-nums">
                      {runDuration(run) || <span className="text-muted">-</span>}
                    </span>
                  </TableCell>
                  <TableCell>
                    <RunStartedBy project={project} run={run} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )
      )}
    </section>
  )
}
