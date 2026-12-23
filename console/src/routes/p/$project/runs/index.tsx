import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Run } from '@/api/client'
import { StatusBadge } from '@/components/StatusBadge'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { targetNoun } from '@/features/jobs/jobs'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { projectRunsQuery } from '@/features/runs/api'
import { RunStartedBy, RunTarget } from '@/features/runs/RunLinks'
import { runDuration, runName, runSeconds } from '@/features/runs/runs'
import { formatDateTime } from '@/lib/format'

// Monitoring › Runs: the project's latest runs of every ingestion and transformation.
export const Route = createFileRoute('/p/$project/runs/')({
  staticData: { template: true },
  loader: ({ context, params }) => context.queryClient.ensureQueryData(projectRunsQuery(params.project)),
  component: RunsPage,
})

function RunsPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: runs } = useSuspenseQuery(projectRunsQuery(project))

  const columns: ListColumn<Run>[] = [
    {
      header: 'Run',
      rowHeader: true,
      width: '12%',
      cell: (run) => (
        <Link to="/p/$project/runs/$run" params={{ project, run: run.id }} className="tabular-nums">
          {runName(run)}
        </Link>
      ),
    },
    {
      header: 'Target',
      cell: (run) => <RunTarget project={project} run={run} />,
      sortValue: (run) => run.target.display_name,
    },
    { header: 'Status', cell: (run) => <StatusBadge status={run.status} />, sortValue: (run) => run.status },
    {
      header: 'Started',
      cell: (run) => (
        <span className="whitespace-nowrap tabular-nums">
          {run.started_at ? formatDateTime(run.started_at) : <span className="text-muted">-</span>}
        </span>
      ),
      sortValue: (run) => run.started_at ?? run.created_at,
    },
    {
      header: 'Duration',
      cell: (run) => <span className="whitespace-nowrap tabular-nums">{runDuration(run) || <span className="text-muted">-</span>}</span>,
      sortValue: runSeconds,
    },
    { header: 'Started by', cell: (run) => <RunStartedBy project={project} run={run} /> },
  ]

  return (
    <ListPage
      breadcrumb={[projectCrumb, { label: 'Runs' }]}
      title="Runs"
      noun={['run', 'runs']}
      rows={runs}
      columns={columns}
      rowKey={(run) => run.id}
      filterText={(run) =>
        [runName(run), run.target.display_name, targetNoun(run.target.kind), run.status, run.started_by?.display_name, run.started_by?.name]
          .filter(Boolean)
          .join(' ')
      }
      filterPlaceholder="Filter by run, target, status or person"
      initialSort={{ column: 3, direction: 'descending' }}
      empty={
        <EmptyState title="No runs yet">
          A run starts with Run on an ingestion, a transformation or a job, or with a job's
          trigger. The latest 100 show here.
        </EmptyState>
      }
    />
  )
}
