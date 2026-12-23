import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Job } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { jobsQuery } from '@/features/jobs/api'
import { describeTrigger, nextRunAt, whatRuns } from '@/features/jobs/jobs'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { TargetLink } from '@/features/runs/TargetLink'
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
      width: '28%',
      sortValue: (job) => {
        const { kind, name } = whatRuns(job)
        return `${kind} ${name}`
      },
      cell: (job) => <Runs project={project} job={job} />,
    },
    {
      header: 'When',
      width: '24%',
      cell: (job) =>
        job.triggers.length === 0 ? (
          <span className="text-muted">when started</span>
        ) : (
          job.triggers.map((trigger, index) => (
            <div key={index}>
              {trigger.kind === 'schedule' ? (
                <>
                  <span className="whitespace-nowrap">{trigger.cron}</span>{' '}
                  <span className="text-muted">{trigger.timezone}</span>
                </>
              ) : (
                describeTrigger(trigger)
              )}
            </div>
          ))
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
      filterText={(job) => {
        const { kind, name } = whatRuns(job)
        return [
          job.display_name,
          kind,
          name,
          job.script?.code_location,
          ...job.triggers.map(describeTrigger),
        ].join(' ')
      }}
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
            ? 'A job runs a Python file or notebook, an ingestion or a transformation: on a schedule, after another run succeeds, or when someone starts it. It can try failed runs again.'
            : 'The project owners create them.'}
        </EmptyState>
      }
    />
  )
}

/** What the job runs: its own file, or a link to its ingestion or transformation. */
function Runs({ project, job }: { project: string; job: Job }) {
  const { icon, kind, name } = whatRuns(job)
  return (
    <span className="flex items-start gap-2">
      <Icon name={icon} className="mt-[3px] text-muted" />
      <span className="min-w-0 wrap-anywhere">
        <span className="text-muted">{kind}</span>{' '}
        {job.script ? (
          <span title={job.script.code_location}>{name}</span>
        ) : (
          <TargetLink project={project} target={job.target} />
        )}
      </span>
    </span>
  )
}
