import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Job } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { jobsQuery } from '@/features/jobs/api'
import { describeTrigger, nextRunAt } from '@/features/jobs/jobs'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/jobs/')({
  staticData: { template: true },
  loader: ({ context, params }) => context.queryClient.ensureQueryData(jobsQuery(params.project)),
  component: JobsPage,
})

function JobsPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: jobs } = useSuspenseQuery(jobsQuery(project))
  const canManage = useCanManageProject(project)

  const create = canManage ? (
    <Link to="/p/$project/jobs/new" params={{ project }} className={buttonStyles()}>
      <Icon name="plus" />
      Create job
    </Link>
  ) : undefined

  const columns: ListColumn<Job>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '26%',
      sortValue: (job) => job.display_name,
      cell: (job) => (
        <span className="inline-flex flex-wrap items-center gap-1.5">
          <Link to="/p/$project/jobs/$job" params={{ project, job: job.id }}>
            {job.display_name}
          </Link>
          {!job.enabled && <Badge>disabled</Badge>}
        </span>
      ),
    },
    {
      header: 'Runs',
      width: '24%',
      sortValue: (job) => job.target.display_name,
      cell: (job) =>
        job.target.kind === 'ingestion' ? (
          <Link
            to="/p/$project/ingestions/$ingestion"
            params={{ project, ingestion: job.target.id }}
          >
            ingestion {job.target.display_name}
          </Link>
        ) : (
          <Link
            to="/p/$project/transformations/$transformation"
            params={{ project, transformation: job.target.id }}
          >
            transformation {job.target.display_name}
          </Link>
        ),
    },
    {
      header: 'When',
      width: '28%',
      cell: (job) =>
        job.triggers.length === 0 ? (
          <span className="text-muted">when started</span>
        ) : (
          job.triggers.map((trigger, index) => <div key={index}>{describeTrigger(trigger)}</div>)
        ),
    },
    {
      header: 'Next',
      sortValue: (job) => (job.enabled ? nextRunAt(job) : null),
      cell: (job) => {
        const next = job.enabled ? nextRunAt(job) : null
        return (
          <span className="whitespace-nowrap tabular-nums">
            {next ? formatDateTime(next) : <span className="text-muted">-</span>}
          </span>
        )
      },
    },
  ]

  return (
    <ListPage
      breadcrumb={[projectCrumb, { label: 'Jobs' }]}
      title="Jobs"
      action={create}
      noun={['job', 'jobs']}
      rows={jobs}
      columns={columns}
      rowKey={(job) => job.id}
      filterText={(job) =>
        `${job.display_name} ${job.target.kind} ${job.target.display_name} ${job.triggers.map(describeTrigger).join(' ')}`
      }
      filterPlaceholder="Filter by name, target or trigger"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState
          title="No jobs yet"
          action={
            canManage && (
              <Link to="/p/$project/jobs/new" params={{ project }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                Create job
              </Link>
            )
          }
        >
          {canManage
            ? 'A job runs an ingestion or a transformation on a schedule, after another target succeeds, and retries failed runs.'
            : 'The project owners create them.'}
        </EmptyState>
      }
    />
  )
}
