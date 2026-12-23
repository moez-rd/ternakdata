import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import {
  createFileRoute,
  Link,
  notFound,
  Outlet,
  useMatchRoute,
  useNavigate,
} from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError, type Job } from '@/api/client'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { EmptyState } from '@/components/ui/EmptyState'
import { MenuItem } from '@/components/ui/Menu'
import { ingestionsQuery } from '@/features/ingestions/api'
import {
  jobQuery,
  jobRunsQuery,
  jobsQuery,
  useDeleteJob,
  useStartJobRun,
  useUpdateJob,
} from '@/features/jobs/api'
import { hasVersions, jobActions } from '@/features/jobs/jobActions'
import { JobAside } from '@/features/jobs/JobAside'
import { jobsAfter, whatRuns } from '@/features/jobs/jobs'
import { RunWithValuesDialog } from '@/features/jobs/RunWithValuesDialog'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { transformationsQuery } from '@/features/transformations/api'
import { publisherOf } from '@/features/versions/permissions'
import { TargetRunActions, TargetRunBanners } from '@/features/versions/TargetRunControls'
import { usePublishedTarget } from '@/features/versions/usePublishedTarget'
import { doneSearch } from '@/lib/done'

export const Route = createFileRoute('/p/$project/jobs/$job')({
  staticData: { template: true },
  validateSearch: doneSearch,
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(jobQuery(params.project, params.job)),
        // For the settings: the targets a trigger may name.
        context.queryClient.ensureQueryData(ingestionsQuery(params.project)),
        context.queryClient.ensureQueryData(transformationsQuery(params.project)),
        context.queryClient.ensureQueryData(jobsQuery(params.project)),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  // Jobs link to one another: the messages and dialogs of one are not the next one's.
  remountDeps: ({ params }) => params,
  notFoundComponent: JobNotFound,
  component: JobPage,
})

function JobPage() {
  const { project, job: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created, saved } = Route.useSearch()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))
  const { data: jobs } = useSuspenseQuery(jobsQuery(project))
  const runs = useQuery(jobRunsQuery(project, id))
  const start = useStartJobRun(project, id)
  const update = useUpdateJob(project, id)
  const remove = useDeleteJob(project, id)
  const navigate = useNavigate()
  const can = jobActions(job, useCanManageProject(project))
  const published = hasVersions(job)
  const owner = { project, family: 'jobs' as const, id }
  const target = usePublishedTarget({
    owner,
    published,
    current: job.script?.published_version ?? null,
    runs: runs.data,
    isStarting: start.isPending,
  })
  const [askingValues, setAskingValues] = useState(false)
  const [toggledState, setToggledState] = useState<'enabled' | 'disabled' | null>(null)
  const params = { project, job: id }
  const onOverview = Boolean(useMatchRoute()({ to: '/p/$project/jobs/$job', params }))
  const after = jobsAfter(job, jobs)

  function toggleEnabled() {
    const next = !job.enabled
    update.mutate(
      { enabled: next },
      { onSuccess: () => setToggledState(next ? 'enabled' : 'disabled') },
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
      badge={!job.enabled && <Badge>disabled</Badge>}
      edit={can.manage ? { to: '/p/$project/jobs/$job/settings', params } : undefined}
      action={
        <TargetRunActions
          canPublish={can.publish}
          waiting={target.waiting}
          disabled={target.runDisabled}
          title={target.code.why}
          onPublish={() => target.setPublishing(true)}
          onRun={() =>
            start.mutate(undefined, { onSuccess: (run) => target.setStartedRun(run) })
          }
        />
      }
      menu={
        (can.runWithValues || can.manage) && (
          <>
            {can.runWithValues && (
              <MenuItem disabled={target.runDisabled} onClick={() => setAskingValues(true)}>
                <Icon name="play" />
                Run with other values…
              </MenuItem>
            )}
            {can.manage && (
              <MenuItem disabled={update.isPending} onClick={toggleEnabled}>
                <Icon name={job.enabled ? 'stop' : 'jobs'} />
                {job.enabled ? 'Disable job' : 'Enable job'}
              </MenuItem>
            )}
          </>
        )
      }
      remove={
        can.manage
          ? {
              noun: 'job',
              name: job.display_name,
              remove,
              onDeleted: () => void navigate({ to: '/p/$project/jobs', params: { project } }),
              blocked: after.length > 0 && <RunsBefore project={project} job={job} after={after} />,
              children: <WhatGoes job={job} />,
            }
          : undefined
      }
      tabs={[
        { label: 'Overview', to: '/p/$project/jobs/$job', params },
        { label: 'Runs', to: '/p/$project/jobs/$job/runs', params, count: runs.data?.length },
        ...(published
          ? [
              {
                label: 'Versions',
                to: '/p/$project/jobs/$job/versions' as const,
                params,
                count: target.versionCount,
              },
            ]
          : []),
      ]}
      banner={
        <>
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
          <TargetRunBanners
            project={project}
            owner={owner}
            noun="job"
            label={job.display_name}
            created={created}
            saved={saved}
            onDismissDone={() => void navigate({ to: '.', search: {}, replace: true })}
            startedRun={target.startedRun}
            onDismissStartedRun={() => target.setStartedRun(null)}
            code={target.code}
            canPublish={can.publish}
            publisher={job.script ? publisherOf('jobs', job.script) : ''}
            versions={
              <Link to="/p/$project/jobs/$job/versions" params={params}>
                Versions
              </Link>
            }
            error={update.error ?? (askingValues ? null : start.error)}
            needsOrchestrator={
              target.needsOrchestrator || (job.enabled && job.triggers.length > 0)
            }
            publishing={target.publishing}
            onPublishingChange={target.setPublishing}
          />
        </>
      }
      aside={onOverview && <JobAside project={project} job={job} latestRun={target.latestRun} />}
    >
      <Outlet />
      {can.runWithValues && Array.isArray(job.parameters) && (
        <RunWithValuesDialog
          parameters={job.parameters}
          open={askingValues}
          onOpenChange={(open) => {
            setAskingValues(open)
            start.reset()
          }}
          pending={start.isPending}
          error={start.error}
          onRun={(request) =>
            start.mutate(request, {
              onSuccess: (run) => {
                setAskingValues(false)
                target.setStartedRun(run)
              },
            })
          }
        />
      )}
    </DetailPage>
  )
}

/** What deleting the job takes with it, and what stays. */
function WhatGoes({ job }: { job: Job }) {
  if (!job.script) {
    return (
      <p>
        This deletes the job: its triggers stop and its runs that still wait are cancelled. Its runs
        stay in the history of its {job.target.kind}.
      </p>
    )
  }
  const kept = whatRuns(job).icon === 'notebook' ? 'logs and notebooks' : 'logs'
  return hasVersions(job) ? (
    <p>
      This deletes the job with its versions and all its runs, with their {kept}. The files in the
      workspace and the tables it wrote stay.
    </p>
  ) : (
    <p>
      This deletes the job with all its runs, with their {kept}. The repository and the tables it
      wrote stay.
    </p>
  )
}

/** Why the job cannot be deleted: others run after it. */
function RunsBefore({ project, job, after }: { project: string; job: Job; after: Job[] }) {
  return (
    <>
      <strong>{job.display_name} cannot be deleted.</strong>{' '}
      {after.map(({ id, display_name: name }, index) => (
        <span key={id}>
          {index > 0 && ', '}
          <Link to="/p/$project/jobs/$job" params={{ project, job: id }}>
            {name}
          </Link>
        </span>
      ))}{' '}
      {after.length === 1 ? 'runs after it. Remove that trigger' : 'run after it. Remove those triggers'}{' '}
      first.
    </>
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
