import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError, type Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { MenuItem } from '@/components/ui/Menu'
import { ingestionsQuery } from '@/features/ingestions/api'
import {
  jobQuery,
  jobRunsQuery,
  useDeleteJob,
  useStartJobRun,
  useUpdateJob,
} from '@/features/jobs/api'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { isQueued } from '@/features/runs/api'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { describeParameters, runName } from '@/features/runs/runs'
import { transformationsQuery } from '@/features/transformations/api'
import { createdSearch } from '@/lib/created'

export const Route = createFileRoute('/p/$project/jobs/$job')({
  staticData: { template: true },
  validateSearch: createdSearch,
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(jobQuery(params.project, params.job)),
        // For the Settings tab and after triggers: the targets a trigger may name.
        context.queryClient.ensureQueryData(ingestionsQuery(params.project)),
        context.queryClient.ensureQueryData(transformationsQuery(params.project)),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: JobNotFound,
  component: JobPage,
})

function JobPage() {
  const { project, job: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))
  const runs = useQuery(jobRunsQuery(project, id))
  const start = useStartJobRun(project, id)
  const update = useUpdateJob(project, id)
  const remove = useDeleteJob(project, id)
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const [startedRun, setStartedRun] = useState<Run | null>(null)
  const [toggledState, setToggledState] = useState<'enabled' | 'disabled' | null>(null)
  const waiting = runs.data?.some(isQueued) ?? false
  const latestRun = runs.data?.[0]
  const does = describeParameters(job.parameters)
  const params = { project, job: id }

  function toggleEnabled() {
    const next = !job.enabled
    update.mutate(
      { enabled: next },
      {
        onSuccess: () => setToggledState(next ? 'enabled' : 'disabled'),
      },
    )
  }

  return (
    <DetailPage
      kind="Job"
      breadcrumb={[
        projectCrumb,
        { label: 'Jobs', to: '/p/$project/jobs', params: { project } },
        { label: job.display_name },
      ]}
      title={job.display_name}
      badge={
        !job.enabled ? (
          <Badge>disabled</Badge>
        ) : (
          latestRun && <StatusBadge status={latestRun.status} />
        )
      }
      summary={
        <>
          Runs{' '}
          {job.target.kind === 'ingestion' ? (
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
          )}
          {does && (
            <>
              {' · '}
              <code>{does}</code>
            </>
          )}
        </>
      }
      action={
        <Button
          type="button"
          disabled={start.isPending || waiting}
          onClick={() => start.mutate(undefined, { onSuccess: (run) => setStartedRun(run) })}
        >
          <Icon name="play" />
          {waiting ? 'Queued…' : 'Run'}
        </Button>
      }
      menu={
        canManage && (
          <MenuItem disabled={update.isPending} onClick={toggleEnabled}>
            {job.enabled ? 'Disable job' : 'Enable job'}
          </MenuItem>
        )
      }
      remove={
        canManage
          ? {
              noun: 'job',
              name: job.display_name,
              remove,
              onDeleted: () => void navigate({ to: '/p/$project/jobs', params: { project } }),
              children: (
                <p>
                  This deletes the job: its triggers stop and its runs that still wait are
                  cancelled. Its runs stay in the history of its {job.target.kind}.
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        { label: 'Overview', to: '/p/$project/jobs/$job', params },
        {
          label: 'Runs',
          to: '/p/$project/jobs/$job/runs',
          params,
          count: runs.data?.length,
        },
        ...(canManage
          ? [{ label: 'Settings', to: '/p/$project/jobs/$job/settings' as const, params }]
          : []),
      ]}
    >
      {created && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => void navigate({ to: '.', search: {}, replace: true })}
        >
          Created job <strong>{job.display_name}</strong>.
        </Banner>
      )}
      {startedRun && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => setStartedRun(null)}
        >
          Started run{' '}
          <Link to="/p/$project/runs/$run" params={{ project, run: startedRun.id }}>
            {runName(startedRun)}
          </Link>
          .
        </Banner>
      )}
      {toggledState && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => setToggledState(null)}
        >
          {toggledState === 'disabled'
            ? 'Job disabled. Its triggers stopped and waiting runs were cancelled.'
            : 'Job enabled. Its schedules start again from now.'}
        </Banner>
      )}
      <ErrorMessage error={start.error ?? update.error} />
      <NoOrchestrator when={waiting || (job.enabled && job.triggers.length > 0)} />
      <Outlet />
    </DetailPage>
  )
}

function JobNotFound() {
  const { job: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Job</h1>
      <EmptyState title="Job not found" className="m-8">
        There is no job with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
